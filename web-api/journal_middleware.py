"""Middleware ASGI du journal du site : une ligne ``site_requests`` par requête HTTP."""
import time
import uuid

import journal
from journal_registry import is_gestion

BODY_CAP = 64 * 1024
UA_MAX = 255


class RequestJournal:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") == "/health":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        holder = {"request_id": uuid.uuid4(), "user_id": None}
        token = journal.current.set(holder)
        state = {"status": None}
        chunks: list[bytes] = []
        size = 0
        kept = 0

        async def wrapped_receive():
            nonlocal size, kept
            message = await receive()
            if message["type"] == "http.request":
                data = message.get("body", b"")
                size += len(data)
                if kept <= BODY_CAP and data:
                    chunks.append(data[: BODY_CAP + 1 - kept])
                    kept += len(chunks[-1])
            return message

        async def wrapped_send(message):
            if message["type"] == "http.response.start" and state["status"] is None:
                state["status"] = message["status"]
            await send(message)

        try:
            await self.app(scope, wrapped_receive, wrapped_send)
        finally:
            try:
                self._record(scope, holder, state["status"], started, b"".join(chunks), kept, size)
            except Exception:
                pass
            journal.current.reset(token)

    @staticmethod
    def _record(scope, holder, status, started, raw, kept, size):
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        route = getattr(scope.get("route"), "path", None)
        method = scope["method"]
        body = None
        if is_gestion(method, route):
            declared = headers.get("content-length")
            declared = int(declared) if declared and declared.isdigit() else (size or None)
            if kept > BODY_CAP:
                body = {"_tronque": True, "taille": declared}
            elif raw:
                body = journal.body_for_log(headers.get("content-type"), raw, declared)
        query = scope.get("query_string", b"").decode("latin-1")
        journal.enqueue({
            "id": holder["request_id"],
            "method": method,
            "path": scope["path"],
            "route": route,
            "query": journal.mask_query(query) or None,
            "status": status if status is not None else 500,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "user_id": holder["user_id"],
            "ip": headers.get("x-client-ip"),
            "user_agent": (headers.get("user-agent") or "")[:UA_MAX] or None,
            "body": body,
        })
