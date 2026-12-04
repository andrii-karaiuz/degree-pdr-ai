import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from backend.app.config import Settings
from backend.app.main import create_app
from deploy.app_service import create_site
from deploy.app_service_start import proxy_allowlist


class AppServiceTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.dist = Path(folder)
        (self.dist / "index.html").write_text("<title>PDR</title>", encoding="utf8")
        (self.dist / "assets").mkdir()
        (self.dist / "assets" / "app-test.js").write_text("export {};", encoding="utf8")
        settings = Settings(
            _env_file=None,
            public_mode=True,
            accounts_enabled=True,
            cookie_secure=True,
            public_origin="https://pdr.example.test",
            allowed_origins=["https://pdr.example.test"],
            auth_secret="a" * 48,
            school_code_secret="b" * 48,
        )
        api = create_app(settings, repository=SimpleNamespace(health=lambda: None))
        self.site = create_site(api, self.dist, "pdr.example.test", "demo.azurewebsites.net")

    def test_spa_media_and_api_routes(self):
        with TestClient(self.site, base_url="https://pdr.example.test") as client:
            page = client.get("/cabinet/settings")
            self.assertEqual(page.status_code, 200)
            self.assertIn("<title>PDR</title>", page.text)
            self.assertEqual(page.headers["x-frame-options"], "DENY")
            self.assertEqual(page.headers["permissions-policy"], "camera=(), geolocation=(), microphone=()")
            self.assertEqual(page.headers["cache-control"], "no-cache")
            self.assertIn("immutable", client.get("/assets/app-test.js").headers["cache-control"])
            for path in ("/assets/missing.js", "/docs", "/openapi.json", "/api/not-a-route"):
                self.assertEqual(client.get(path).status_code, 404, path)
            self.assertEqual(client.get("/api/health").json()["database"], "ok")

    def test_platform_host_only_gets_health(self):
        with TestClient(self.site, base_url="http://demo.azurewebsites.net") as client:
            self.assertEqual(client.get("/").json()["status"], "ok")
            self.assertEqual(client.get("/api/health").status_code, 200)
            self.assertEqual(client.get("/api/session").status_code, 400)
            self.assertEqual(client.get("https://unexpected.example.test/").status_code, 400)

    def test_tls_forwarding_requires_known_proxy(self):
        with TestClient(ProxyHeadersMiddleware(self.site, trusted_hosts="192.0.2.10"),
                        base_url="http://pdr.example.test", client=("192.0.2.20", 1234)) as client:
            self.assertEqual(client.get("/", headers={"X-Forwarded-Proto": "https"}).status_code, 400)
        with TestClient(ProxyHeadersMiddleware(self.site, trusted_hosts="192.0.2.10"),
                        base_url="http://pdr.example.test", client=("192.0.2.10", 1234)) as client:
            self.assertEqual(client.get("/", headers={"X-Forwarded-Proto": "https"}).status_code, 200)
        for unsafe in ("", "*", "0.0.0.0/0", "::/0"):
            with self.assertRaises(ValueError):
                proxy_allowlist(unsafe)

    def test_proxy_does_not_use_client_supplied_leftmost_ip(self):
        api = FastAPI()

        @api.get("/api/client")
        async def show_client(request: Request):
            return PlainTextResponse(request.client.host)

        app = ProxyHeadersMiddleware(create_site(api, self.dist, "pdr.example.test"),
                                     trusted_hosts="192.0.2.10")
        with TestClient(app, base_url="http://pdr.example.test", client=("192.0.2.10", 1234)) as client:
            response = client.get("/api/client", headers={
                "X-Forwarded-For": "203.0.113.123, 198.51.100.85",
                "X-Forwarded-Proto": "https",
            })
            self.assertEqual(response.text, "198.51.100.85")


if __name__ == "__main__":
    unittest.main()
