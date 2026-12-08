# client-ip-service

A small web service that returns the caller's IP address, with a CI pipeline that
lints, tests, builds, scans, publishes, deploys it to Kubernetes with Helm and
smoke-tests it. When the pipeline fails, an LLM reads the failed logs and posts a
short diagnosis.

- **App**: Python 3.13, FastAPI
- **Image**: `ghcr.io/shavitzilber/client-ip-service:<commit-sha>`
- **Chart**: [`charts/client-ip`](charts/client-ip)
- **Pipeline**: [`.github/workflows/ci.yml`](.github/workflows/ci.yml)

## Endpoints

| Path      | Purpose                    | Example response       |
| --------- | -------------------------- | ---------------------- |
| `/`       | The client's originating IP | `{"ip": "203.0.113.7"}` |
| `/health` | Liveness check             | `{"status": "ok"}`     |
| `/ready`  | Readiness check            | `{"status": "ready"}`  |

There are no external dependencies, so both paths mean the same thing: the process
is serving HTTP. They stay separate so the chart can wire a liveness probe and a
readiness probe independently if readiness ever checks more than liveness.

### How the IP is determined

The app uses the first hop in `X-Forwarded-For`, then `X-Real-IP`, then the TCP
peer address. Each value must parse as an IP (IPv4 or IPv6); otherwise that source
is skipped. Only the first `X-Forwarded-For` hop is considered—the rest of the
chain is ignored even if it contains valid addresses.

- **Use a single trusted ingress that overwrites `X-Forwarded-For`.** The first hop
  is treated as the client. Extra hops are not consulted.
- **The headers are only as trustworthy as the proxy that sets them.** Behind an
  ingress or load balancer they carry the real client address. Without one, a
  client can send the header itself and choose the answer. Expose the service only
  through a proxy that overwrites these headers.
- **Through `kubectl port-forward` the answer is `127.0.0.1`.** Port-forward
  connects to the pod from inside, so that is what the app sees. This is expected
  in the local and CI setups below; a public IP appears once the service sits
  behind a real ingress or load balancer.
- **If no source yields a valid IP**, `GET /` responds with **503** and
  `{"detail":"could not determine client IP"}`.

## Run locally

### With Python

```sh
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

ruff check .
ruff format --check .
python -m pytest                   # unit tests

uvicorn app.main:app --port 8080   # optional: serve on http://localhost:8080
```

### With Docker

```sh
docker build -t client-ip-service:local .
docker run --rm -p 8080:8080 client-ip-service:local
curl http://localhost:8080/
```

### On Kubernetes with kind and Helm

Requires Docker, [kind](https://kind.sigs.k8s.io/), kubectl and Helm.

```sh
docker build -t client-ip-service:local .
kind create cluster --name client-ip
kind load docker-image client-ip-service:local --name client-ip

helm upgrade --install client-ip charts/client-ip \
  --namespace staging --create-namespace \
  --set image.repository=client-ip-service \
  --set image.tag=local \
  --wait

kubectl -n staging port-forward svc/client-ip 8080:80
# in another terminal:
curl http://localhost:8080/health
curl http://localhost:8080/

kind delete cluster --name client-ip
```

This path uses an image you build on your machine (`client-ip-service:local`).
CI builds the same Dockerfile, pushes to GHCR as
`ghcr.io/shavitzilber/client-ip-service:<commit-sha>`, and the deploy job pulls
that image on the runner (see below).

## CI pipeline

The pipeline runs on every push to `main` and on every pull request.

| Job | What it does |
| --- | --- |
| **Lint and test** | `ruff check`, `ruff format --check`, then `pytest`. Any failure stops the pipeline. |
| **Build, scan and push image** | Builds the image, scans it with Trivy, and pushes it to GHCR only if the scan passes. |
| **Helm lint, deploy and smoke test** | `helm lint` with `image.tag` set to the commit SHA, creates a kind cluster on the runner, deploys the pushed image to the `staging` namespace with `helm upgrade --install --wait`, then smoke-tests `/health` and checks that `/` returns JSON with an `ip` field (via port-forward, usually `127.0.0.1`). |
| **AI failure diagnosis** | Runs only if a job above failed. See [AI failure diagnosis](#ai-failure-diagnosis). |
| **Notify** | Always runs. Posts a `ci/pipeline` commit status (success or failure) linking to the run. |

Details worth knowing:

- **Image tag.** The image is tagged with the full commit SHA. On pull requests
  that is the PR's head commit, and every job checks out that same commit, so a
  tag always matches the code inside the image.
- **Where the image is published.** GitHub Container Registry:
  `ghcr.io/shavitzilber/client-ip-service`, one tag per commit SHA.
- **Staging cluster.** CI creates a throwaway kind cluster on the GitHub-hosted
  runner so `helm upgrade --install` and the smoke test run end-to-end without an
  AWS account, EKS credentials, or a long-lived staging environment, while still
  proving the chart and GHCR image work together on Kubernetes. What that setup
  cannot do, and how the same chart would be deployed for real, is in
  [Limitations and a production path](#limitations-and-a-production-path).
- **Supply chain.** Actions are pinned to commit SHAs, and each job is granted
  only the token permissions it needs.

### Image scan

Trivy scans the built image before it is pushed. The job fails on `HIGH` or
`CRITICAL` vulnerabilities that have a fix available; unfixed ones are not
reported, since there is nothing to upgrade to. The report is printed in the job
log and attached to the run as the `trivy-report` artifact.

The image itself is multi-stage on `python:3.13-alpine`: the build stage installs
dependencies into a virtualenv, and the runtime stage contains only that
virtualenv and the app code. It applies Alpine security updates, has no `pip`,
and runs as a non-root user.

### AI failure diagnosis

When any job fails, the `diagnose` job runs
[`scripts/diagnose_failure.py`](scripts/diagnose_failure.py), which:

1. Lists jobs in the workflow run and keeps those whose conclusion is `failure`
   (skipped jobs are ignored), with the names of failed steps.
2. Downloads each failed job's log and keeps the last 12,000 characters.
3. Sends them to an LLM, asking for the failing step, the likely root cause and a
   suggested fix.
4. Posts the answer as a comment on the pull request (or on the commit, for a
   push to `main`) and in the run's summary page.

If the API key is missing, the LLM call fails, or the response is unexpected,
the diagnose step prints a `::warning::` and exits cleanly, so it never hides
the real pipeline failure.

Configuration, under the repository's Settings > Secrets and variables > Actions:

| Name | Kind | Required | Default |
| --- | --- | --- | --- |
| `LLM_API_KEY` | Secret | Yes for a diagnosis comment | - |
| `LLM_MODEL` | Variable | No | `gemini-3.8-flash` |
| `LLM_BASE_URL` | Variable | No | Gemini's OpenAI-compatible endpoint |

The script calls the OpenAI-style chat completions API, so any compatible
provider works by changing the two variables.

## Helm chart

Everything below is set in [`charts/client-ip/values.yaml`](charts/client-ip/values.yaml).

- **Probes.** `livenessProbe` (`/health`), `readinessProbe` (`/ready`), and
  `startupProbe` (`/health`) are passed to the container as written in
  `values.yaml`, so any Kubernetes probe field can be changed.
- **Resources.** Requests of 50m CPU / 64Mi memory and limits of 200m CPU / 128Mi
  memory by default.
- **Security.** Pod and container `securityContext` in `values.yaml`: non-root
  (UID 10001, matching the image), `seccompProfile: RuntimeDefault`, read-only
  root filesystem, all capabilities dropped, and a writable `emptyDir` at `/tmp`
  for anything that needs a temp path.

## Limitations and a production path

Kind is the whole cluster, both on a laptop and in CI. The job creates it and the runner deletes it when the job ends, so there is nothing to inspect afterward and no address a reviewer can open in a browser. In production the same chart would install onto a cluster that stays up, such as EKS. CI would drop `kind create cluster` and `kind load`, authenticate with GitHub OIDC to an IAM role, and run `helm upgrade --install` against that cluster. The node pulls `ghcr.io/shavitzilber/client-ip-service:<commit-sha>` itself, so the package is public or the namespace has an image-pull secret.

The Service is `ClusterIP`. The only way in is `kubectl port-forward`, which connects from inside the cluster, so `/` returns `127.0.0.1`. The chart has no Ingress, and the kind cluster has no ingress controller or load balancer. The Service would stay `ClusterIP`. An Ingress in front of it, served by the AWS Load Balancer Controller or ingress-nginx, would be the public entry, with TLS terminated there (ACM on AWS, or cert-manager).

`X-Forwarded-For` is trusted as sent. That is correct only behind a proxy that overwrites the header. Nothing in this setup does that. The Ingress controller above is that proxy: it overwrites the header, which is what makes `/` return the caller's address instead of the proxy's.

The app needs no Secret, and the chart stores none. If it later needed a token, the value
would stay out of the chart. [External Secrets](https://external-secrets.io/) (e.g. syncing
from AWS Secrets Manager) or SOPS with age would create a Kubernetes Secret, and the
Deployment would load that Secret with `envFrom`. A Kubernetes Secret is base64, not
encryption, so the ciphertext belongs in SOPS or the external store, not in `values.yaml`.
