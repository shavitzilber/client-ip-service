from fastapi.testclient import TestClient

from app.main import app

PEER_IP = "192.0.2.10"
client = TestClient(app, client=(PEER_IP, 50000))


def test_returns_first_address_of_x_forwarded_for():
    response = client.get("/", headers={"X-Forwarded-For": "203.0.113.7, 10.0.0.1"})
    assert response.status_code == 200
    assert response.json() == {"ip": "203.0.113.7"}


def test_x_forwarded_for_wins_over_x_real_ip():
    headers = {"X-Forwarded-For": "203.0.113.7", "X-Real-IP": "198.51.100.4"}
    assert client.get("/", headers=headers).json() == {"ip": "203.0.113.7"}


def test_falls_back_to_x_real_ip():
    response = client.get("/", headers={"X-Real-IP": "198.51.100.4"})
    assert response.json() == {"ip": "198.51.100.4"}


def test_falls_back_to_socket_peer():
    assert client.get("/").json() == {"ip": PEER_IP}


def test_empty_x_forwarded_for_is_ignored():
    assert client.get("/", headers={"X-Forwarded-For": " "}).json() == {"ip": PEER_IP}


def test_ipv6_from_x_forwarded_for():
    assert client.get("/", headers={"X-Forwarded-For": "2001:db8::1"}).json() == {
        "ip": "2001:db8::1"
    }


def test_invalid_x_forwarded_for_falls_back():
    headers = {"X-Forwarded-For": "not-an-ip", "X-Real-IP": "198.51.100.4"}
    assert client.get("/", headers=headers).json() == {"ip": "198.51.100.4"}


def test_invalid_x_forwarded_for_does_not_use_later_hops():
    headers = {"X-Forwarded-For": "not-an-ip, 203.0.113.7"}
    assert client.get("/", headers=headers).json() == {"ip": PEER_IP}


def test_health():
    assert False, "deliberate failure to exercise AI diagnosis"
    
#def test_health():
#    response = client.get("/health")
#    assert response.status_code == 200
#    assert response.json() == {"status": "ok"}


def test_ready():
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
