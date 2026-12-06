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

### How the IP is determined

The app returns the first address in `X-Forwarded-For`, then `X-Real-IP`, then the
address of the TCP connection. Two things follow from that:

- **The headers are only as trustworthy as the proxy that sets them.** Behind an
  ingress or load balancer they carry the real client address. Without one, a
  client can send the header itself and choose the answer. Expose the service only
  through a proxy that overwrites these headers.
- **Through `kubectl port-forward` the answer is `127.0.0.1`.** Port-forward
  connects to the pod from inside, so that is what the app sees. This is expected
  in the local and CI setups below; a public IP appears once the service sits
  behind a real ingress or load balancer.

## Run locally

### With Python

```sh
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

uvicorn app.main:app --port 8080   # serve on http://localhost:8080
python -m pytest                   # unit tests
ruff check . && ruff format --check .   # lint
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

To deploy a published image instead of a local build, drop `image.repository` and
set `image.tag` to a commit SHA from `main`. This local kind path does not use
GitHub Actions; it is enough to run and click through the app on your machine.

## CI pipeline

The pipeline runs on every push to `main` and on every pull request.

| Job | What it does |
| --- | --- |
| **Lint and test** | `ruff check`, `ruff format --check`, then `pytest`. Any failure stops the pipeline. |
| **Build, scan and push image** | Builds the image, scans it with Trivy, and pushes it to GHCR only if the scan passes. |
| **Helm lint, deploy and smoke test** | `helm lint`, creates a kind cluster on the runner, deploys the pushed image to the `staging` namespace with `helm upgrade --install --wait`, then calls `/health` and `/` with `curl -f`. |
| **AI failure diagnosis** | Runs only if a job above failed. See [AI failure diagnosis](#ai-failure-diagnosis). |
| **Notify** | Always runs. Posts a `ci/pipeline` commit status (success or failure) linking to the run. |

Details worth knowing:

- **Image tag.** The image is tagged with the full commit SHA. On pull requests
  that is the PR's head commit, and every job checks out that same commit, so a
  tag always matches the code inside the image.
- **Where the image is published.** GitHub Container Registry:
  `ghcr.io/shavitzilber/client-ip-service`, one tag per commit SHA.
- **Staging cluster.** CI uses a throwaway kind cluster on the GitHub-hosted
  runner, so the pipeline needs no cloud account or cluster credentials. The
  runner cannot reach a kind cluster on your laptop. In a real setup the same
  Helm install would target **EKS** (or similar): store a kubeconfig (or use
  OIDC) as a GitHub Actions secret, drop the `kind create` / `kind load` steps,
  and `helm upgrade` against that cluster. For running the app **without** CI,
  use the local kind steps above.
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
and runs as a non-root user. It is about 27 MB compressed.

### AI failure diagnosis

When any job fails, the `diagnose` job runs
[`scripts/diagnose_failure.py`](scripts/diagnose_failure.py), which:

1. Asks the GitHub API which jobs and steps of the run failed.
2. Downloads the logs of those jobs and keeps the last 12,000 characters of each.
3. Sends them to an LLM, asking for the failing step, the likely root cause and a
   suggested fix.
4. Posts the answer as a comment on the pull request (or on the commit, for a
   push to `main`) and in the run's summary page.

If the LLM call fails, the job prints a warning and exits cleanly, so it never
hides the real failure.

Configuration, under the repository's Settings > Secrets and variables > Actions:

| Name | Kind | Required | Default |
| --- | --- | --- | --- |
| `LLM_API_KEY` | Secret | Yes | - |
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
- **Security.** The pod runs as a non-root user with a read-only root filesystem
  and no Linux capabilities.

### Secrets

The chart contains no secrets and never creates one. The app needs none, and the
CI kind cluster is thrown away after the job, so this pipeline does not create a
Secret.

A Kubernetes Secret is **not encryption**. `kubectl create secret --from-literal`
only base64-encodes the value; it is readable by anyone who can `kubectl get
secret` or who captured the command line. Do not put values in `values.yaml` or
in the templates either.

If the app later needed a token, keep it encrypted with
[SOPS](https://github.com/getsops/sops) and [age](https://github.com/FiloSottile/age),
decrypt onto the cluster as a Secret, then pass only the name into Helm:

```sh
# Encrypt a Secret manifest (commit only the .enc.yaml file)
sops --age "$AGE_PUBLIC_KEY" -e client-ip-secrets.yaml > client-ip-secrets.enc.yaml

# At deploy time: decrypt, apply, then point the chart at the object
sops -d client-ip-secrets.enc.yaml | kubectl apply -n staging -f -
helm upgrade --install client-ip charts/client-ip -n staging \
  --set existingSecret=client-ip-secrets
```

The age private key stays out of git (a local file, or a GitHub Actions secret
if CI must decrypt). On a cluster that stays up, External Secrets Operator plus
Vault is the same idea: something else writes the Secret, the chart still only
receives `existingSecret`.

CI secrets are separate: the pipeline uses the built-in `GITHUB_TOKEN` for the
registry and for comments, and `LLM_API_KEY` from GitHub Actions secrets.
