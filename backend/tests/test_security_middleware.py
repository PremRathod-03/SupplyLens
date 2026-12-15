from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.security.middleware import SecurityMiddleware


def client(**overrides):
    settings = Settings(_env_file=None, postgres_password='test', neo4j_password='test',
        auth_enabled=True, viewer_token=SecretStr('viewer'), analyst_token=SecretStr('analyst'),
        operator_token=SecretStr('operator'), **overrides)
    app = FastAPI()
    app.add_middleware(SecurityMiddleware, settings=settings)
    @app.get('/api/v1/data')
    def data(): return {'ok': True}
    @app.post('/api/v1/events')
    def event(): return {'ok': True}
    return TestClient(app)


def test_roles_and_scope():
    c = client()
    assert c.get('/api/v1/data').status_code == 401
    assert c.get('/api/v1/data', headers={'Authorization':'Bearer viewer'}).status_code == 200
    assert c.post('/api/v1/events', headers={'Authorization':'Bearer analyst'}).status_code == 403
    assert c.post('/api/v1/events', headers={'Authorization':'Bearer operator'}).status_code == 200
    assert client(authorized_scope='OTHER').get('/api/v1/data', headers={'Authorization':'Bearer viewer'}).status_code == 403


def test_rate_and_size_limits():
    c = client(requests_per_minute=1, max_request_bytes=1024)
    headers = {'Authorization':'Bearer viewer'}
    assert c.get('/api/v1/data', headers={**headers, 'Content-Length':'1025'}).status_code == 413
    assert c.get('/api/v1/data', headers=headers).status_code == 429
