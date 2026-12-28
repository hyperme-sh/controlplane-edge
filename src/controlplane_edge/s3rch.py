"""Narrow browser authority for the static s3r.ch client."""
from __future__ import annotations

import re
import time

from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import Response

from controlplane_edge.edge_settings import parse_cors_origins

ENROLLMENT_PATHS = {"/auth/sea/challenge", "/auth/sea/complete"}
PRODUCTION_ORIGINS = {"https://s3r.ch", "https://www.s3r.ch"}
CLIENT = "s3rch-web"
ORIGINS = {"https://s3r.ch", "https://www.s3r.ch", "https://test.s3r.ch"}
KEY = re.compile(r"[A-Za-z0-9_-]{64}\.[A-Za-z0-9_-]{64}")
STORAGE = "/api/v1/storage/"
ACL = "/api/v1/acl/sociacl/"
TURN = "/api/v1/turn/allocate"
PAYLOAD = re.compile(STORAGE + r"media/payloads/media_p_[a-f0-9]{192}_[a-f0-9]{32}/(ciphertext|wrap)(/[a-f0-9]{64})?")
ATTEST = "/api/v1/oracles/v0/attest"
EVENTS = {
    f"/api/v1/events/{family}/{operation}": f"{family}:{operation}"
    for family, operations in (
        ("room-webhooks", ("subscribe", "list", "inbox", "remove")),
        ("social", ("account", "consent", "post", "revoke")),
    )
    for operation in operations
}
SANDBOX = {
    "/api/v1/payments/v0/intent": "payments:sandbox:intent",
    "/api/v1/payments/v0/receipt": "payments:sandbox:receipt",
}
TEST_ISSUER = "https://auth.test.hyperme.sh/realms/controlplane"
POST_SCOPES = {
    STORAGE + "media/observe": "storage:media:observe",
    STORAGE + "media/retire": "storage:media:retire",
    STORAGE + "allocations/issue": "storage:allocations:issue",
    TURN: "turn:allocate",
}


def media_scope(method, path):
    if method == "POST":
        return POST_SCOPES.get(path)
    match = PAYLOAD.fullmatch(path)
    if match and method == "GET" and (match[2] or match[1] == "ciphertext"):
        return "storage:media:payload:read"
    if match and method == "PUT" and match[2]:
        return "storage:media:payload:write"
    return None


def squad_operation(method, path):
    base = "/api/v1/hypermesh/"
    if method == "PUT":
        return path == base + "squad/bot-bindings"
    bot = r"bots/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
    return method == "POST" and (
        path in {base + "squad/account-link/challenge", base + "squad/account-link/submit"}
        or bool(re.fullmatch(base + bot + r"/forum/(tasks|control|task-status)", path)))


def browser_scope(method, path):
    if squad_operation(method, path):
        return "openid"
    if method == "POST" and path == ATTEST:
        return "oracles:attest"
    if method == "POST" and path in EVENTS:
        return EVENTS[path]
    if method == "POST" and path in SANDBOX:
        return SANDBOX[path]
    if path.startswith(ACL):
        if method != "POST":
            return None
        route = path[len(ACL):]
        if route in ("contacts/read", "contacts/config", "contacts/write"):
            return "acl:contacts:" + ("write" if route.endswith("/write") else "read")
        if re.fullmatch(r"statements/[A-Za-z0-9_-]{1,128}/(create|rotate)", route):
            return "acl:statements:write"
        match = re.fullmatch(r"(statements|delegations)/[A-Za-z0-9_-]{1,128}/(snapshot|append)", route)
        if match:
            return f"acl:{match[1]}:" + ("read" if match[2] == "snapshot" else "write")
        if route == "vault":
            return "acl:vault:read"
        if re.fullmatch(r"media/[a-z0-9/-]+", route):
            # ACL also checks operation-specific read, write and owner authority.
            return "acl:media:read"
        return None
    match = re.fullmatch(STORAGE + r"(objects|records)/([A-Za-z0-9_-]+)(?:/[A-Za-z0-9_-]+)*", path)
    if not match:
        return media_scope(method, path)
    family = match[1]
    if family == "records":
        if match[2] in ("vault", "experiments"):
            return None
        if match[2] == "media":
            family = match[2]
    action = {"GET": "read", "HEAD": "read", "PUT": "write"}.get(method)
    return f"storage:{family}:{action}" if action else None


def browser_tenant(request, claims, settings, issuer, claimed):
    """Called only after bearer validation. No caller input chooses a tenant."""
    tenant = settings.s3rch_tenant
    scopes = claims.get("scope")
    origins = request.headers.getlist("origin")
    audience = claims.get("aud")
    if isinstance(audience, str):
        audience = [audience]
    path = request.url.path
    squad = squad_operation(request.method, path)
    if squad and (issuer != TEST_ISSUER or origins != ["https://test.s3r.ch"]):
        raise ValueError("TEST Squad required")
    if squad or path == ATTEST or path in SANDBOX or path in EVENTS:
        if "x-tenant-id" in request.headers or "x-api-key" in request.headers:
            raise ValueError("Browser product credentials must be unambiguous")
    if path in EVENTS and (not settings.s3rch_events or issuer != TEST_ISSUER
                           or origins != ["https://test.s3r.ch"]):
        raise ValueError("TEST events required")
    if path in SANDBOX and (not settings.s3rch_sandbox or issuer != TEST_ISSUER
                            or origins != ["https://test.s3r.ch"]):
        raise ValueError("TEST sandbox required")
    required = browser_scope(request.method, path)
    if (not tenant or not tenant.int or not issuer or claims.get("iss") != issuer
            or type(claims.get("exp")) is not int or claims["exp"] <= time.time()
            or not isinstance(audience, list) or CLIENT not in audience
            or claims.get("typ") != "Bearer" or "purpose" in claims
            or not isinstance(claims.get("sub"), str) or not claims["sub"].strip()
            or not all(isinstance(claims.get(k), str) and KEY.fullmatch(claims[k])
                       for k in ("principal", "currentKey"))
            or len(request.headers.getlist("authorization")) != 1
            or request.headers.getlist("x-tenant-id") not in ([], [str(tenant)])
            or claimed not in (None, tenant) or "cookie" in request.headers
            or (origins and (len(origins) != 1 or origins[0] not in ORIGINS
                             or origins[0] not in parse_cors_origins(settings.cors_origins)))
            or not isinstance(scopes, str) or required not in scopes.split()):
        raise ValueError("Browser binding refused")
    return tenant


class BrowserCors:
    """Use explicit non-cookie CORS on browser data routes, preserving portal policy elsewhere."""
    def __init__(self, app, origins, enabled):
        self.enabled = enabled
        self.enrollment = CORSMiddleware(app, allow_origins=sorted(PRODUCTION_ORIGINS),
            allow_methods=["POST"], allow_headers=["Authorization", "Content-Type"],
            allow_credentials=False)
        self.other_origins = set(origins) - ORIGINS
        self.browser = CORSMiddleware(app, allow_origins=sorted(ORIGINS.intersection(origins)),
            allow_methods=["GET", "HEAD", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "If-Match", "If-None-Match", "X-Media-Owner"],
            expose_headers=["ETag"], allow_credentials=False)
        self.default = CORSMiddleware(app, allow_origins=origins or ["*"],
            allow_credentials=bool(origins) and "*" not in origins, allow_methods=["*"], allow_headers=["*"])

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] in ENROLLMENT_PATHS:
            return await self.enrollment(scope, receive, send)
        if scope["type"] == "http" and self.enabled:
            request = Request(scope)
            origins = request.headers.getlist("origin")
            method = request.headers.get("access-control-request-method") if request.method == "OPTIONS" else request.method
            if origins and (squad_operation(method, scope["path"]) or
                            scope["path"].startswith((ACL, STORAGE)) or scope["path"] in (TURN, ATTEST, *SANDBOX, *EVENTS)):
                if len(origins) == 1 and origins[0] in self.other_origins:
                    return await self.default(scope, receive, send)
                if len(origins) != 1 or "cookie" in request.headers:
                    return await Response(status_code=403)(scope, receive, send)
                return await self.browser(scope, receive, send)
        return await self.default(scope, receive, send)
