# Agent instructions (client-ip-service)

Guidance for coding agents working in this repository. Human-facing runbooks and limitations live in [README.md](README.md); keep that file accurate when behavior or deployment changes.

## What this is

Small FastAPI service that returns the caller’s IP (`GET /`), plus `/health` and `/ready` for Kubernetes probes. CI lint-tests, builds a multi-stage Alpine image, Trivy-scans before push to GHCR, deploys with Helm to a throwaway kind cluster, and optionally runs LLM failure diagnosis.

## Repository layout

| Path | Role |
|------|------|
| `app/main.py` | Application: IP resolution, health endpoints |
| `tests/test_main.py` | HTTP-level tests (`TestClient`) |
| `requirements.txt` | Runtime deps (pinned); used by Docker build |
| `requirements-dev.txt` | Dev deps + `-r requirements.txt`; used by CI and local dev |
| `pyproject.toml` | Python `>=3.13`, Ruff `target-version`, pytest `testpaths` |
| `Dockerfile` | Multi-stage image; runtime user UID **10001** |
| `charts/client-ip/` | Helm chart; probe paths and security in `values.yaml` |
| `.github/workflows/ci.yml` | Pipeline; image tag = PR head SHA or `github.sha` |
| `scripts/diagnose_failure.py` | Stdlib-only; posts LLM diagnosis on CI failure |

## Commands (verify before finishing Python changes)

```sh
pip install -r requirements-dev.txt
ruff check .
ruff format --check .
python -m pytest
```

Windows: use `.venv\Scripts\python.exe -m pytest` after creating a venv.

Helm (no cluster required): `helm lint charts/client-ip --set image.tag=test`

## Coding conventions

- **Scope**: This is a take-home-sized service. Prefer minimal diffs; do not add databases, ingress, observability stacks, or extra packages unless explicitly requested.
- **Python**: 3.13. Pin versions in `requirements*.txt`; use `pyproject.toml` for tool config, not as the install source for CI/Docker unless the user asks to migrate.
- **Style**: Match existing code. Run Ruff; do not reformat unrelated files.
- **Tests**: Behavior-focused tests in `tests/`. For IP logic, cover precedence (`X-Forwarded-For` first hop → `X-Real-IP` → socket peer), invalid values skipped, and IPv6 if touching `client_ip`.
- **Commits**: Only when the user asks. Do not change git config or force-push.

## Client IP (`GET /`) — do not change silently

- **Precedence**: First hop of `X-Forwarded-For`, then `X-Real-IP`, then TCP peer.
- **First hop only**: Later entries in `X-Forwarded-For` are ignored even if the first hop is invalid.
- **Validation**: Values must parse with stdlib `ipaddress`; invalid header values are skipped.
- **Trust**: Headers are trustworthy only behind a proxy that overwrites them; document boundary changes in README.
- **503**: Returned only when no valid source remains (`could not determine client IP`).

## Health endpoints

`/health` and `/ready` currently mean the same thing (no external dependencies). Keep both URLs so the chart can attach separate liveness and readiness probes. Do not fake dependency checks without a real dependency.

## Kubernetes / Helm

- Container listens on **8080**; Service maps **80 → 8080**.
- **Security** in `values.yaml` must stay aligned with README: `runAsUser`/`runAsGroup` **10001**, read-only root FS, drop all capabilities, `emptyDir` mount at `/tmp` for read-only root compatibility.
- Do not document security features that are not in the chart templates.

## CI / Docker

- Image: `ghcr.io/<owner>/client-ip-service:<full-sha>`.
- Trivy must pass before push; do not bypass scan gates in workflow changes without user intent.
- Deploy job smoke-tests `/health` and `/`; kind + port-forward implies `127.0.0.1` on `/` — expected.

## `diagnose_failure.py`

- Keep **stdlib only** (no new dependencies for this script).
- Failures must not fail the workflow as a whole: use warnings and clean exit on LLM/API errors.
- Preserve prompt-injection caution in the system prompt when editing.

## When editing docs

- Update [README.md](README.md) when user-visible behavior, endpoints, CI secrets, or chart defaults change.
- Keep AGENTS.md in sync only when agent workflow or architectural invariants change.