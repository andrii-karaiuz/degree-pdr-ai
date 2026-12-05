import asyncio
import unittest

from httpx import ASGITransport, AsyncClient
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.app.request_limits import RequestLimits


class RequestLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_body_limit_applies_before_route_for_known_and_streamed_sizes(self):
        received = []

        async def endpoint(scope, receive, send):
            body = await Request(scope, receive).body()
            received.append(body)
            await JSONResponse({'size': len(body)})(scope, receive, send)

        async def streamed(*chunks):
            for chunk in chunks:
                yield chunk

        app = RequestLimits(endpoint, body_bytes=8)
        async with AsyncClient(transport=ASGITransport(app=app), base_url='https://fixture.invalid') as client:
            self.assertEqual((await client.post('/api/fixture', content=b'123456789')).status_code, 413)
            self.assertEqual((await client.patch('/api/fixture', content=streamed(b'1234', b'56789'))).status_code, 413)
            self.assertEqual((await client.post('/api/fixture', content=streamed(b'1234', b'5678'))).json(), {'size': 8})
            self.assertEqual((await client.post('/api/fixture')).json(), {'size': 0})
            self.assertEqual((await client.post('/external-route', content=b'123456789')).status_code, 200)
        self.assertEqual(received, [b'12345678', b'', b'123456789'])

    async def test_only_offline_delivery_uses_the_limit_and_releases_slots(self):
        entered = asyncio.Event()
        unblock = asyncio.Event()

        async def endpoint(scope, receive, send):
            if scope['path'] == '/api/account/offline/media/1':
                entered.set()
                await unblock.wait()
            await JSONResponse({'ok': True})(scope, receive, send)

        app = RequestLimits(endpoint, media_slots=1, media_wait=.01)
        async with AsyncClient(transport=ASGITransport(app=app), base_url='https://fixture.invalid') as client:
            held = asyncio.create_task(client.get('/api/account/offline/media/1'))
            try:
                await asyncio.wait_for(entered.wait(), timeout=1)
                response = await client.get('/api/theory/illustrations/2', headers={'X-PDR-Offline-Media': '1'})
                self.assertEqual((response.status_code, response.headers['Retry-After']), (503, '2'))
                self.assertEqual((await client.get('/api/theory/illustrations/2')).status_code, 200)
            finally:
                unblock.set()
                await held
            self.assertEqual((await client.get('/api/account/offline/media/2')).status_code, 200)
