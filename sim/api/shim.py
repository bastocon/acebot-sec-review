"""Harness adapter for the search API (not a finding).

The bot client in the snapshot calls /collections/<name>/... routes, while the provided API snapshot
serves the same routes without the prefix (the two copies are at different versions). This ASGI
wrapper strips the prefix so both snapshots can talk to each other. Collection management calls are
answered with a no-op, i.e. the simulation uses one single index, like the provided API code.
It also adds /__sim/reset_rate_limits so the test suite is not throttled by the in-memory limiter.
"""
import json
import re

from app.app import app as real_app
import app.app as real_module

PREFIX = re.compile(r"^/collections/[^/]+(/.*)$")


async def _json(send, status, body):
    data = json.dumps(body).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": data})


async def app(scope, receive, send):
    if scope["type"] == "http":
        path = scope["path"]
        if path == "/__sim/reset_rate_limits":
            # Harness-only: tests run far more requests per minute than real usage.
            with real_module._RATE_LOCK:
                real_module._RATE_BUCKETS.clear()
            return await _json(send, 200, {"ok": True})
        if path == "/collections":
            return await _json(send, 200, {"ok": True, "note": "sim: single collection"})
        m = PREFIX.match(path)
        if m:
            scope = dict(scope, path=m.group(1), raw_path=m.group(1).encode())
    await real_app(scope, receive, send)
