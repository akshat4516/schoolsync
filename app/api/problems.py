"""Every error leaves as application/problem+json (RFC 9457)."""
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout
from starlette.exceptions import HTTPException

from app.errors import ServiceError


def problem(status: int, code: str, title: str, detail: str, headers: dict | None = None, **extra: Any) -> JSONResponse:
    return JSONResponse({"type": f"urn:schoolsync:problem:{code}", "title": title, "status": status, "detail": detail,
                         **extra}, status, headers, media_type="application/problem+json")


def from_service_error(exc: ServiceError) -> JSONResponse:
    return problem(exc.status, exc.code, exc.title, exc.detail, **exc.extra)


def internal_error() -> JSONResponse:
    return problem(500, "internal_error", "Something went wrong",
                   "The service hit an unexpected error. Quote the X-Request-ID header when you report it.")


def register(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    def service_error(_: Request, exc: ServiceError):
        return from_service_error(exc)

    @app.exception_handler(RequestValidationError)
    def validation_error(request: Request, exc: RequestValidationError):
        places = [(".".join(str(p) for p in e["loc"] if p != "body") or "body", e["msg"]) for e in exc.errors()[:10]]
        code = "invalid_suggestion" if "/suggestions" in request.url.path else "invalid_request"
        return problem(422, code, "The request is not valid", "; ".join(f"{where}: {msg}" for where, msg in places))

    @app.exception_handler(HTTPException)
    def http_error(_: Request, exc: HTTPException):
        title = HTTPStatus(exc.status_code).phrase
        return problem(exc.status_code, title.lower().replace(" ", "_"), title, str(exc.detail), exc.headers)

    @app.exception_handler(PoolTimeout)
    def busy(_: Request, exc: PoolTimeout):
        return problem(503, "unavailable", "The service is busy", "No database connection was free. Try again shortly.")
