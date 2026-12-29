from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
import pytest
from backend import security
from backend.security import consume, LimitExceeded


def test_durable_limit(seeded):
    expiry = datetime.now(timezone.utc) + timedelta(minutes=1)
    consume("test-bucket", 2, expiry)
    consume("test-bucket", 2, expiry)
    with pytest.raises(LimitExceeded):
        consume("test-bucket", 2, expiry)


def test_model_budget_fails_closed(seeded, monkeypatch):
    monkeypatch.setattr(security, "MODEL_DAILY_LIMIT", 0)
    with pytest.raises(LimitExceeded):
        security.model_limit()
    monkeypatch.setattr(security, "MODEL_DAILY_LIMIT", 1)
    security.model_limit()
    with pytest.raises(LimitExceeded):
        security.model_limit()


def test_cloud_requires_token_and_limits_writes(seeded, monkeypatch):
    from backend import main
    token = "test-token-" + "x" * 32
    monkeypatch.setattr(main, "CLOUD_MODE", True)
    monkeypatch.setattr(main, "DEMO_ACCESS_TOKEN", token)
    monkeypatch.setattr(security, "DEMO_ACCESS_TOKEN", token)
    with TestClient(main.app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/session").json() == {"protected": True, "authorized": False}
        assert client.get("/api/overview").status_code == 401
        assert client.post("/api/calls", json={"visit_id":"v1","text":"2"}).status_code == 401
        headers = {"X-Demo-Token": token}
        assert client.get("/api/session", headers=headers).json()["authorized"]
        assert client.get("/api/overview", headers=headers).status_code == 200


def test_readiness_checks_partial_configuration(seeded, monkeypatch):
    from backend import main
    token = "test-token-" + "x" * 32
    monkeypatch.setattr(main, "CLOUD_MODE", True)
    monkeypatch.setattr(main, "DEMO_ACCESS_TOKEN", token)
    monkeypatch.setattr(security, "DEMO_ACCESS_TOKEN", token)
    monkeypatch.setattr(main, "CLOUD_DATABASES_CONFIGURED", False)
    monkeypatch.setattr(main, "POSTGRES_CONFIGURED", True)
    monkeypatch.setattr(main, "MONGO_CONFIGURED", False)
    with TestClient(main.app) as client:
        assert client.get("/api/readiness").status_code == 401
        headers = {"X-Demo-Token": token}
        assert client.get("/api/readiness", headers=headers).json() == {
            "postgres": True, "mongo": False, "ready": False}
        assert client.get("/api/overview", headers=headers).status_code == 503
