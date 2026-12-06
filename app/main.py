from fastapi import FastAPI, Request

app = FastAPI(title="client-ip-service")


def client_ip(request: Request) -> str:
    """Return the originating client IP.

    A proxy (ingress, load balancer) puts the real client address in
    X-Forwarded-For or X-Real-IP. Without a proxy, the socket peer is the client.
    """
    forwarded_for = request.headers.get("x-forwarded-for", "")
    first_hop = forwarded_for.split(",")[0].strip()
    if first_hop:
        return first_hop

    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip

    return request.client.host


@app.get("/")
def root(request: Request) -> dict[str, str]:
    return {"ip": client_ip(request)}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}
