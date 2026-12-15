"""Single scope bearer authentication and bounded in-process request controls."""
from collections import OrderedDict
from hmac import compare_digest
from threading import Lock
from time import monotonic

from starlette.responses import JSONResponse


class SecurityMiddleware:
    def __init__(self, app, settings):
        self.app, self.settings = app, settings
        self.windows = OrderedDict()
        self.lock = Lock()

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        headers = dict(scope['headers'])
        path = scope['path']

        async def reject(status, message):
            await JSONResponse({'error': {'message': message}}, status_code=status)(scope, receive, send)

        if path == '/api/v1/health/live' or scope['method'] == 'OPTIONS':
            return await self.app(scope, receive, send)
        role = 'operator' if not self.settings.auth_enabled else None
        if self.settings.auth_enabled:
            auth = headers.get(b'authorization', b'').decode('latin1')
            token = auth[7:] if auth.startswith('Bearer ') else ''
            for name in ('viewer', 'analyst', 'operator'):
                secret = getattr(self.settings, name + '_token')
                if secret and token and compare_digest(token, secret.get_secret_value()):
                    role = name
            if not role:
                return await reject(401, 'Authentication required')
        if self.settings.authorized_scope != 'LOCAL_DEMO':
            return await reject(403, 'Scope unavailable')
        scope.setdefault('state', {}).update(role=role, authorized_scope='LOCAL_DEMO')
        read_posts = ('/api/v1/query', '/api/v1/retrieval/', '/api/v1/simulate')
        if role == 'viewer' and scope['method'] != 'GET' and not any(path.startswith(p) for p in read_posts):
            return await reject(403, 'Analyst access required')
        if role != 'operator' and (path.startswith('/api/v1/worker') or path.startswith('/api/v1/events')
                                   or path.startswith('/api/v1/documents') and scope['method'] != 'GET'):
            return await reject(403, 'Operator access required')
        key = (scope.get('client') or ('unknown',))[0]
        now = monotonic()
        with self.lock:
            start, count = self.windows.pop(key, (now, 0))
            if now - start >= 60:
                start, count = now, 0
            self.windows[key] = (start, count + 1)
            if len(self.windows) > 4096:
                self.windows.popitem(last=False)
        if count >= self.settings.requests_per_minute:
            return await reject(429, 'Request limit exceeded')
        try:
            length = int(headers.get(b'content-length', b'0'))
        except ValueError:
            return await reject(400, 'Invalid request length')
        if length < 0 or length > self.settings.max_request_bytes:
            return await reject(413, 'Request too large')
        consumed = 0
        async def bounded_receive():
            nonlocal consumed
            message = await receive()
            consumed += len(message.get('body', b''))
            if consumed > self.settings.max_request_bytes:
                from starlette.exceptions import HTTPException
                raise HTTPException(413, 'Request too large')
            return message
        await self.app(scope, bounded_receive, send)
