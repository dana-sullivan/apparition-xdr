import uuid
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from apparition import __version__
from apparition.auth import resolve_principal, safe_next
from apparition.config import Settings
from apparition.db import Database
from apparition.errors import APIError
from apparition.routers.api import router as api_router
from apparition.routers.pages import router as pages_router
from apparition.routers.usage import router as usage_router
from apparition.seed import ensure_accounts, seed_if_empty
from apparition.telemetry import from_request
from apparition.templating import STATIC_DIR, render

API_DESCRIPTION = """
Local simulation of an XDR console. Apparition does not scan hosts, isolate networks,
collect files, or open outbound connections unless webhook or syslog forwarding is
explicitly configured.

Authenticate with `Authorization: Bearer <token>` from `POST /api/v1/auth/login`,
or with the `X-API-Key` header. Demo credentials are printed in the README and on
the login page.

Successful responses use `{"ok": true, "data": ...}`. Errors use
`{"ok": false, "error": {"code": "...", "message": "..."}}`.
"""

PUBLIC_PATHS = {"/api/v1/health", "/api/v1/auth/login"}


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(
        title="Apparition XDR (simulation)",
        version=__version__,
        description=API_DESCRIPTION,
        docs_url=None,
        redoc_url=None,
        openapi_url="/openapi.json",
    )
    app.state.settings = settings
    database = Database(settings.db_path)
    database.migrate()
    seed_if_empty(database, settings)
    ensure_accounts(database)
    app.state.db = database

    @app.middleware("http")
    async def annotate(request: Request, call_next):
        request.state.request_id = uuid.uuid4().hex[:16]
        length = request.headers.get("content-length")
        if length:
            try:
                too_big = int(length) > 100_000
            except ValueError:
                too_big = False
            if too_big:
                from_request(
                    request,
                    actor="anonymous",
                    action="request.rejected",
                    target=request.url.path,
                    result="failure",
                    source="api" if request.url.path.startswith("/api/") else "ui",
                    details={"code": "too_large"},
                )
                return JSONResponse(
                    {
                        "ok": False,
                        "error": {"code": "too_large", "message": "Request body is limited to 100 KB"},
                    },
                    status_code=413,
                    headers=_base_headers(request),
                )
        response = await call_next(request)
        for key, value in _base_headers(request).items():
            response.headers.setdefault(key, value)
        if not request.url.path.startswith("/static"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(APIError)
    async def handle_api_error(request: Request, exc: APIError):
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                {"ok": False, "error": {"code": exc.code, "message": exc.message}},
                status_code=exc.status,
            )
        if exc.status == 401:
            return RedirectResponse(f"/login?next={quote(safe_next(request.url.path))}", status_code=303)
        return _html_error(request, exc.status, exc.message)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError):
        message = "Request is invalid"
        errors = exc.errors()
        if errors:
            loc = ".".join(str(part) for part in errors[0].get("loc", []) if part != "body")
            detail = errors[0].get("msg", "invalid")
            message = f"{loc}: {detail}" if loc else str(detail)
        principal = getattr(request.state, "principal", None)
        from_request(
            request,
            actor=getattr(principal, "username", None) or "anonymous",
            action="request.invalid",
            target=request.url.path,
            result="failure",
            source="api" if request.url.path.startswith("/api/") else "ui",
            session_id=getattr(principal, "session_id", "-"),
            details={"message": message[:180]},
        )
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                {"ok": False, "error": {"code": "invalid", "message": message}},
                status_code=422,
            )
        return _html_error(request, 422, message)

    @app.exception_handler(HTTPException)
    async def handle_http(request: Request, exc: HTTPException):
        message = exc.detail if isinstance(exc.detail, str) else "Request failed"
        if exc.status_code == 404:
            message = "That page is not in this console."
        if not request.url.path.startswith("/static"):
            from_request(
                request,
                actor="anonymous",
                action="request.not_found" if exc.status_code == 404 else "request.failed",
                target=request.url.path,
                result="failure",
                source="api" if request.url.path.startswith("/api/") else "ui",
                details={"status": exc.status_code},
            )
        if request.url.path.startswith("/api/"):
            code = "not_found" if exc.status_code == 404 else "error"
            return JSONResponse(
                {"ok": False, "error": {"code": code, "message": message}},
                status_code=exc.status_code,
            )
        if exc.status_code == 401:
            return RedirectResponse(f"/login?next={quote(safe_next(request.url.path))}", status_code=303)
        return _html_error(request, exc.status_code, message)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")

    app.include_router(api_router)
    app.include_router(usage_router)
    app.include_router(pages_router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.openapi = lambda: _openapi(app)
    return app


def _base_headers(request: Request) -> dict:
    return {
        "X-Request-Id": getattr(request.state, "request_id", ""),
        "X-Apparition-Simulation": "1",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "X-Frame-Options": "DENY",
    }


def _html_error(request: Request, status: int, message: str):
    principal = getattr(request.state, "principal", None)
    if principal is None:
        principal = resolve_principal(request)
    user = principal.as_public() if principal is not None else None
    return render(
        request,
        "error.html",
        status_code=status,
        user=user,
        active="",
        status=status,
        message=message,
    )


def _openapi(app: FastAPI) -> dict:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    schema["servers"] = [{"url": "/"}]
    components = schema.setdefault("components", {})
    components["securitySchemes"] = {
        "ApiKey": {
            "type": "apiKey",
            "in": "header",
            "name": "X-API-Key",
            "description": "Demo API key, for example hk_demo_analyst_4e8d1a6c0f52",
        },
        "Bearer": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "session",
            "description": "Token returned by POST /api/v1/auth/login",
        },
    }
    for path, methods in schema.get("paths", {}).items():
        for method, operation in methods.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            if path in PUBLIC_PATHS:
                operation["security"] = []
            else:
                operation["security"] = [{"ApiKey": []}, {"Bearer": []}]
    app.openapi_schema = schema
    return schema


