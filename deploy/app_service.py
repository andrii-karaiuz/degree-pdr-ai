"""Serve the existing API and built React application from a single App Service."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.staticfiles import StaticFiles


def create_site(api, dist, public_host, platform_host=None):
    static = StaticFiles(directory=dist)

    async def site(scope, receive, send):
        if scope["type"] == "lifespan":
            await api(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return

        request = Request(scope)
        path = request.url.path
        host = request.headers.get("host", "").lower()
        probe = (
            platform_host
            and host == platform_host
            and request.method == "GET"
            and path in {"/", "/api/health"}
        )
        if probe:
            # Azure uses its default hostname for platform probes. Only expose liveness there.
            health_scope = dict(scope, path="/api/health", raw_path=b"/api/health", query_string=b"")
            health_scope["headers"] = [
                (key, value) for key, value in scope["headers"] if key != b"host"
            ] + [(b"host", public_host.encode("ascii"))]
            await api(health_scope, receive, send)
            return
        if host != public_host:
            await PlainTextResponse("Invalid host", status_code=400)(scope, receive, send)
            return
        if path == "/api" or path.startswith("/api/"):
            await api(scope, receive, send)
            return

        headers = {
            "Strict-Transport-Security": "max-age=31536000",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
            "Content-Security-Policy": "frame-ancestors 'none'",
            "Cache-Control": "no-cache",
        }
        if request.url.scheme != "https":
            response = PlainTextResponse("HTTPS is required", status_code=400)
        elif path == "/openapi.json" or path.split("/")[1] in {"docs", "redoc"}:
            response = PlainTextResponse("Not found", status_code=404)
        elif request.method not in {"GET", "HEAD"}:
            response = PlainTextResponse("Method not allowed", status_code=405)
        else:
            asset = path.startswith(("/assets/", "/brand/")) or path in {
                "/assets", "/brand", "/sw.js", "/manifest.webmanifest",
            }
            try:
                response = await static.get_response(static.get_path(scope), scope)
            except HTTPException as error:
                if error.status_code != 404:
                    response = PlainTextResponse("Invalid request", status_code=error.status_code)
                elif asset:
                    response = PlainTextResponse("Not found", status_code=404)
                else:
                    response = await static.get_response("index.html", scope)
            if path.startswith("/assets/") and response.status_code in {200, 206, 304}:
                headers["Cache-Control"] = "public, max-age=31536000, immutable"
        response.headers.update(headers)
        await response(scope, receive, send)

    return site


def create_app():
    from backend.app.config import Settings
    from backend.app.main import app as api

    settings = Settings()
    if not settings.public_mode:
        raise RuntimeError("App Service requires the existing public-mode security checks")
    return create_site(
        api,
        Path(__file__).resolve().parents[1] / "frontend" / "dist",
        urlsplit(settings.public_origin).hostname,
        os.environ.get("WEBSITE_HOSTNAME", "").lower() or None,
    )
