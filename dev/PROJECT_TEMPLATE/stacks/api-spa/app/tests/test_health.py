from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_ok():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ping_has_server_time():
    response = client.get("/api/ping")
    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "pong"
    assert "server_time" in body
