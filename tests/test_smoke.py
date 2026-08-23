"""Smoke tests, so CI is green and meaningful from the first push."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_reports_ok():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_health_lists_the_feature_checkpoints():
    """The wiring map is how the health endpoint stays honest about what exists."""
    wired = client.get("/api/health").json()["wired"]
    assert "authorization_gate" in wired
    assert "retrieval" in wired
