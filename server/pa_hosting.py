"""Optional trusted gateway mode; unset OFFICE_PA_KEY preserves standalone usage."""
import os
import re
import secrets
from starlette.responses import JSONResponse
from server.config import WORKSPACE

class PAHostingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        key = os.getenv("OFFICE_PA_KEY", "")
        if not key or scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers", []))
        supplied = headers.get(b"x-pa-office-key", b"").decode("utf-8", "replace")
        user = headers.get(b"x-pa-office-user", b"").decode("utf-8", "replace")
        if not secrets.compare_digest(supplied, key) or not re.fullmatch(r"[1-9][0-9]*", user):
            return await JSONResponse({"detail": "PA gateway authentication required"}, status_code=401)(scope, receive, send)
        if scope["path"].startswith("/api/ai/"):
            return await JSONResponse({"detail": "AI is not enabled in Handy Tools"}, status_code=404)(scope, receive, send)
        token = WORKSPACE.set("user-" + user)
        try:
            return await self.app(scope, receive, send)
        finally:
            WORKSPACE.reset(token)
