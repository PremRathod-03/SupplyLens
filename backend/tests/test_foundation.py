import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

from app.config import Settings
from app.db.connections import Connections
from app.main import create_app


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "unit-test")
    monkeypatch.setenv("NEO4J_PASSWORD", "unit-test")
    return Settings()


def test_invalid_config(settings, monkeypatch):
    monkeypatch.setenv("POSTGRES_PORT", "70000")
    with pytest.raises(ValidationError):
        Settings()


def test_liveness_and_error(settings):
    with TestClient(create_app(settings)) as client:
        live = client.get("/api/v1/health/live")
        assert live.json() == {"status": "live"}
        error = client.get("/missing")
        assert error.status_code == 404
        assert error.json()["error"]["trace_id"] == error.headers["x-trace-id"]
        assert error.headers["x-trace-id"] != live.headers["x-trace-id"]


@pytest.mark.parametrize("healthy", [True, False])
def test_readiness(settings, monkeypatch, healthy):
    def probe(*args, **kwargs):
        if not healthy:
            raise ConnectionError()

    with TestClient(create_app(settings)) as client:
        monkeypatch.setattr(Connections, "postgres", probe)
        monkeypatch.setattr(
            client.app.state.db.graph, "verify_connectivity", lambda: None
        )
        response = client.get("/api/v1/health/ready")
        assert response.status_code == (200 if healthy else 503)
        assert response.json()["dependencies"] == {"postgres": healthy, "neo4j": True}


@pytest.mark.integration
def test_real_databases():
    app = create_app()
    with TestClient(app) as client:
        assert client.get("/api/v1/health/ready").status_code == 200
        with app.state.db.sql.connect() as conn:
            assert conn.execute(
                text("SELECT EXISTS(SELECT FROM pg_extension WHERE extname='vector')")
            ).scalar_one()


def test_disconnected_databases_leave_application_live(settings, monkeypatch):
    monkeypatch.setenv("POSTGRES_PORT", "1")
    monkeypatch.setenv("NEO4J_PORT", "1")
    monkeypatch.setenv("POSTGRES_HOST", "127.0.0.1")
    monkeypatch.setenv("NEO4J_HOST", "127.0.0.1")
    with TestClient(create_app(Settings())) as client:
        failure = client.get("/api/v1/health/ready")
        assert failure.status_code == 503
        assert failure.json()["dependencies"] == {"postgres": False, "neo4j": False}
        assert failure.json()["error"]["trace_id"] == failure.headers["x-trace-id"]
        assert client.get("/api/v1/health/live").status_code == 200
