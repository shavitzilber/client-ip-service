import ipaddress

from fastapi import FastAPI, HTTPException, Request

app = FastAPI(title="client-ip-service")


def _parse_ip(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def client_ip(request: Request) -> str:
    """Return the originating client IP.

    A proxy (ingress, load balancer) puts the real client address in
    X-Forwarded-For or X-Real-IP. Without a proxy, the socket peer is the client.
    Invalid header values are skipped; only the first X-Forwarded-For hop is used.
    """
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if ip := _parse_ip(forwarded_for.split(",")[0]):
        return ip

    if ip := _parse_ip(request.headers.get("x-real-ip", "")):
        return ip

    if request.client and (ip := _parse_ip(request.client.host)):
        return ip

    raise HTTPException(status_code=503, detail="could not determine client IP")


@app.get("/")
def root(request: Request) -> dict[str, str]:
    return {"ip": client_ip(request)}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}
