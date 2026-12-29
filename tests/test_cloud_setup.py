import pytest

from backend import cloud_setup


def test_cloud_setup_requires_remote_tls_databases(monkeypatch):
    monkeypatch.setattr(cloud_setup, "CLOUD_MODE", True)
    monkeypatch.setattr(cloud_setup, "MONGO_DB", "repairflow_demo")
    monkeypatch.setattr(cloud_setup, "DATABASE_URL", "postgresql://user@db.example.com/demo?sslmode=require")
    monkeypatch.setattr(cloud_setup, "MONGO_URL", "mongodb+srv://user@cluster.example.com")
    cloud_setup.validate_cloud_config()

    for url in ("postgresql://user@localhost/demo?sslmode=require",
                "postgresql://user@127.0.0.1/demo?sslmode=require",
                "postgresql://user@db.example.com/demo"):
        monkeypatch.setattr(cloud_setup, "DATABASE_URL", url)
        with pytest.raises(ValueError):
            cloud_setup.validate_cloud_config()


def test_cloud_setup_rejects_wrong_mode_and_mongo(monkeypatch):
    monkeypatch.setattr(cloud_setup, "CLOUD_MODE", True)
    monkeypatch.setattr(cloud_setup, "MONGO_DB", "repairflow_demo")
    monkeypatch.setattr(cloud_setup, "DATABASE_URL", "postgresql://user@db.example.com/demo?sslmode=require")
    monkeypatch.setattr(cloud_setup, "MONGO_URL", "mongodb://localhost:27017")
    with pytest.raises(ValueError):
        cloud_setup.validate_cloud_config()
    monkeypatch.setattr(cloud_setup, "MONGO_URL", "mongodb+srv://user@cluster.example.com")
    monkeypatch.setattr(cloud_setup, "MONGO_DB", "repairflow")
    with pytest.raises(ValueError):
        cloud_setup.validate_cloud_config()
