import re
from dataclasses import dataclass

from fastapi import Depends, Request

from apparition import domain
from apparition.errors import APIError
from apparition.permissions import has_capability, role_label
from apparition.telemetry import from_request, infer_source

COOKIE = "apparition_session"


@dataclass
class Principal:
    id: int
    username: str
    display_name: str
    role: str
    auth_method: str
    session_id: str
    msp_id: str | None = None

    def as_public(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name,
            "role": self.role,
            "msp_id": self.msp_id,
        }


def safe_next(value: str | None) -> str:
    if not value:
        return "/"
    if not value.startswith("/") or value.startswith("//") or "\\" in value or "://" in value:
        return "/"
    return value


def actor_name(username: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", username or ""):
        return username
    return "unknown"


def resolve_principal(request: Request) -> Principal | None:
    db = request.app.state.db
    api_key = request.headers.get("x-api-key", "").strip()
    if api_key:
        user = domain.user_by_api_key(db, api_key)
        if user is None:
            request.state.auth_error = "bad_api_key"
            return None
        return Principal(
            id=user["id"],
            username=user["username"],
            display_name=user["display_name"],
            role=user["role"],
            auth_method="api_key",
            session_id=f"apikey:{user['id']}",
            msp_id=user.get("msp_id"),
        )

    header = request.headers.get("authorization", "")
    token = ""
    method = ""
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        method = "bearer"
    elif request.cookies.get(COOKIE):
        token = request.cookies.get(COOKIE, "")
        method = "cookie"
    if not token:
        request.state.auth_error = "missing"
        return None
    user = domain.user_by_token(db, token)
    if user is None:
        request.state.auth_error = "bad_token" if method == "bearer" else "bad_cookie"
        return None
    return Principal(
        id=user["id"],
        username=user["username"],
        display_name=user["display_name"],
        role=user["role"],
        auth_method=method,
        session_id=user["public_id"],
        msp_id=user.get("msp_id"),
    )


def _reject(request: Request) -> None:
    reason = getattr(request.state, "auth_error", "missing")
    action = "auth.api_key" if reason == "bad_api_key" else "auth.unauthorized"
    source = "api" if request.url.path.startswith("/api/") else "ui"
    from_request(
        request,
        actor="anonymous",
        action=action,
        target=request.url.path,
        result="failure",
        source=source,
        details={"reason": reason},
    )


def require_principal(request: Request) -> Principal:
    cached = getattr(request.state, "principal", None)
    if isinstance(cached, Principal):
        return cached
    if getattr(request.state, "auth_failed", False):
        raise APIError(401, "unauthorized", "Authentication required")
    principal = resolve_principal(request)
    if principal is None:
        request.state.auth_failed = True
        _reject(request)
        raise APIError(401, "unauthorized", "Authentication required")
    request.state.principal = principal
    if principal.auth_method == "api_key" and not getattr(request.state, "api_key_logged", False):
        request.state.api_key_logged = True
        from_request(
            request,
            actor=principal.username,
            action="auth.api_key",
            target=f"user:{principal.username}",
            result="success",
            session_id=principal.session_id,
            source="api",
            auth_method="api_key",
        )
    return principal


def require_page_user(request: Request) -> Principal:
    principal = getattr(request.state, "principal", None)
    if isinstance(principal, Principal):
        return principal
    principal = resolve_principal(request)
    if principal is None:
        if getattr(request.state, "auth_error", "missing") != "missing":
            _reject(request)
        raise APIError(401, "unauthorized", "Authentication required")
    request.state.principal = principal
    return principal


def require_capability(capability: str):
    def dependency(request: Request, principal: Principal = Depends(require_principal)) -> Principal:
        if not has_capability(principal.role, capability):
            from_request(
                request,
                actor=principal.username,
                action="permission.denied",
                target=request.url.path,
                result="denied",
                session_id=principal.session_id,
                source=infer_source(request, principal),
                auth_method=principal.auth_method,
                details={
                    "required_capability": capability,
                    "role": principal.role,
                    "method": request.method,
                },
            )
            raise APIError(403, "forbidden", f"Not permitted for the {role_label(principal.role)} role")
        return principal

    return dependency
