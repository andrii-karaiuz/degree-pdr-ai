"""Bound API body buffering and parallel delivery of offline media."""

import asyncio

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class RequestLimits:
    def __init__(self, app: ASGIApp, *, body_bytes=2 * 1024 * 1024, media_slots=6, media_wait=3):
        self.app = app
        self.body_bytes = body_bytes
        self.media_slots = asyncio.BoundedSemaphore(media_slots)
        self.media_wait = media_wait

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope['type'] != 'http' or not scope['path'].startswith('/api/'):
            return await self.app(scope, receive, send)

        method = scope['method']
        headers = Headers(scope=scope)
        path = scope['path']
        offline_media = path.startswith('/api/account/offline/media/') or (
            path.startswith('/api/theory/illustrations/') and headers.get('x-pdr-offline-media') == '1'
        )
        if method in ('GET', 'HEAD') and offline_media:
            try:
                await asyncio.wait_for(self.media_slots.acquire(), timeout=self.media_wait)
            except TimeoutError:
                response = JSONResponse({'detail': 'Завантаження офлайн-матеріалів зайняте. Спробуйте пізніше.'},
                                        status_code=503, headers={'Retry-After': '2', 'Cache-Control': 'no-store'})
                return await response(scope, receive, send)
            try:
                return await self.app(scope, receive, send)
            finally:
                self.media_slots.release()

        if method not in ('POST', 'PUT', 'PATCH', 'DELETE'):
            return await self.app(scope, receive, send)

        async def reject():
            response = JSONResponse({'detail': 'Запит перевищує допустимий розмір.'}, status_code=413)
            await response(scope, receive, send)

        length = headers.get('content-length', '').lstrip('0')
        if length.isascii() and length.isdigit() and (
                len(length) > len(str(self.body_bytes)) or int(length) > self.body_bytes):
            return await reject()

        body = bytearray()
        while True:
            message = await receive()
            if message['type'] == 'http.disconnect':
                return
            chunk = message.get('body', b'')
            if len(body) + len(chunk) > self.body_bytes:
                return await reject()
            body.extend(chunk)
            if not message.get('more_body', False):
                break

        async def replay():
            nonlocal body
            if body is None:
                return await receive()
            result = {'type': 'http.request', 'body': bytes(body), 'more_body': False}
            body = None
            return result

        return await self.app(scope, replay, send)
