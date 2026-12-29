from fastapi.testclient import TestClient
from backend import main, public_demo, security


def test_public_creation_limits():
    class Connection:
        def execute(self, query, params):
            self.caps = params[1]
            self.buckets = params[0]
            return self

        def fetchall(self):
            return self.buckets

    conn = Connection()
    security.public_limit("test-client", creating=True, conn=conn)
    assert conn.caps == [20, 10]  # Global and per-client hourly limits.


def test_wrong_pin_never_opens_a_workspace():
    assert public_demo.create_session("0000") is None
    assert public_demo.create_session("1234 ") is None


def test_public_pin_login_is_separate_from_owner(monkeypatch):
    monkeypatch.setattr(main, "CLOUD_MODE", True)
    monkeypatch.setattr(main, "PUBLIC_DEMO_ENABLED", True)
    monkeypatch.setattr(main, "DEMO_ACCESS_TOKEN", "owner-" + "x" * 32)
    monkeypatch.setattr(main, "public_limit", lambda *a, **k: None)
    token = "a" * 43
    monkeypatch.setattr(public_demo, "create_session", lambda pin: token if pin == "1234" else None)
    monkeypatch.setattr(public_demo, "authorize", lambda value, client: (0, "digest") if value == token else None)
    with TestClient(main.app) as client:
        assert client.post("/api/public/session", json={"pin": "0000"}).status_code == 401
        response = client.post("/api/public/session", json={"pin": "1234"})
        assert response.status_code == 200 and response.json()["token"] == token
        assert client.get("/api/session", headers={"X-Public-Session": token}).json()["mode"] == "public"
        assert client.get("/api/overview", headers={"X-Demo-Token": "1234"}).status_code == 401
