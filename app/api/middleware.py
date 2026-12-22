"""The one place a request is tied to a school group, and logged.

This is ASGI middleware rather than a FastAPI dependency because FastAPI reads the body before it runs dependencies:
a caller with no key could otherwise be told their JSON is broken instead of getting a 401.
"""
import hmac
import logging
import time
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import Response

from app import logs
from app.api.problems import internal_error, problem

log = logging.getLogger("schoolsync.request")


class TenantGate:
    def __init__(self, app, api_keys: dict[str, str]):
        self.app = app
        self.api_keys = [(key.encode(), tenant) for key, tenant in api_keys.items()]

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = time.perf_counter()
        request_id = str(uuid4())
        status = None
        tokens = logs.request_id.set(request_id), logs.tenant_id.set(None)

        async def send_with_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            refusal = self._admit(scope)
            await (refusal or self.app)(scope, receive, send_with_id)
        except Exception:
            log.exception("unhandled error")
            if status is not None:
                raise  # too late to change the response
            await internal_error()(scope, receive, send_with_id)
        finally:
            log.info("request", extra={"fields": {
                "method": scope["method"], "path": scope["path"], "status": status,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1)}})
            logs.request_id.reset(tokens[0])
            logs.tenant_id.reset(tokens[1])

    def _admit(self, scope) -> Response | None:
        """Sets state.tenant_id and returns None, or returns the refusal. Handlers use only state.tenant_id."""
        parts = scope["path"].split("/")
        if parts[1:2] != ["v1"]:
            return None  # API docs and unknown paths: no school data there
        tenant = self._tenant_for(Headers(scope=scope).get("x-api-key", ""))
        if tenant is None:
            return problem(401, "unauthorized", "Unauthorized", "Send a valid API key in the X-Api-Key header.")
        logs.tenant_id.set(tenant)
        if parts[2:4] != ["tenants", tenant]:
            # The same answer whether or not the other group exists.
            return problem(404, "not_found", "Not found", "There is nothing here for this API key.")
        scope.setdefault("state", {})["tenant_id"] = tenant
        return None

    def _tenant_for(self, key: str) -> str | None:
        given = key.encode()
        found = None
        for known, tenant in self.api_keys:
            if hmac.compare_digest(given, known):
                found = tenant
        return found
