"""Unified JWT + API key + tenant extraction for REST and GraphQL (request.state)."""

from __future__ import annotations

import logging
import uuid
import re
from typing import Any

from controlplane_identity.internal_token import request_has_internal_token
from controlplane_identity.security.api_key_exchange_jwt import mint_api_key_session_jwt
from controlplane_api.config import settings as api_settings
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from controlplane_edge.s3rch import CLIENT, ENROLLMENT_PATHS, PRODUCTION_ORIGINS, browser_tenant
from controlplane_edge.api_keys_client import validate_api_key_remote
from controlplane_edge.auth_utils import resolve_bearer_claims
from controlplane_edge.closure_auth import closure_claims, closure_route
from controlplane_edge.edge_settings import GatewayCrossCuttingSettings
from controlplane_edge.host_setup_auth import resolve_setup_claims
from controlplane_edge.operator_routes import signed_delivery
from controlplane_edge.public_paths import is_public_path, is_contact_lane_path

SITE_TOKEN_HEAD = "hm_site_"
TEST_SYNTHETIC_MEMBER = "/auth/startup/identity/synthetic-member"
TEST_CONTROLPLANE_ISSUER = "https://auth.test.hyperme.sh/realms/controlplane"


def looks_like_site_machine_token(raw: str) -> bool:
    """Opaque spanopticon site token. Not a JWT — hypermesh-service verifies."""

    return raw.startswith(SITE_TOKEN_HEAD) and len(raw) > len(SITE_TOKEN_HEAD)


_SITE_ID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_SITE_ROUTES = {
    "POST": (
        r"/api/v1/hypermesh/site/jobs",
        r"/api/v1/auditor/v0/tickets",
        rf"/api/v1/auditor/v0/tickets/{_SITE_ID}/ack",
        r"/api/v1/grants/v0/grants",
    ),
    "GET": (
        rf"/api/v1/hypermesh/site/jobs/{_SITE_ID}",
        rf"/api/v1/hypermesh/site/devices/{_SITE_ID}",
        rf"/api/v1/auditor/v0/tickets/{_SITE_ID}",
        r"/api/v1/grants/v0/grants",
        rf"/api/v1/grants/v0/grants/{_SITE_ID}",
    ),
}


def site_token_route(path: str, method: str) -> bool:
    """Only routes whose owning upstream validates opaque site credentials."""
    return any(re.fullmatch(pattern, path) for pattern in _SITE_ROUTES.get(method, ()))


def fleet_verifier_route(path: str, method: str) -> bool:
    return method == "POST" and path == "/api/v1/oracles/fleet/verify"


def bot_agent_route(path: str, method: str) -> bool:
    """Only the three agent operations authenticated by the owning Plane."""
    return method == "POST" and re.fullmatch(
        rf"/api/v1/hypermesh/bots/{_SITE_ID}/agent/(?:heartbeat|claim|complete)", path
    ) is not None


TENANT_CLAIM = "https://spanopticon.dev/tenant_id"
_RETIRED_TENANT_CLAIM = "https://panopticon.dev/tenant_id"


def _tenant_from_claims(claims: dict[str, Any] | None) -> uuid.UUID | None:
    if not claims:
        return None
    if _RETIRED_TENANT_CLAIM in claims:
        raise ValueError("Retired tenant claim; reauthenticate with the current issuer")
    # All current tenant aliases must agree.
    tenants = {
        uuid.UUID(str(claims[key]))
        for key in (TENANT_CLAIM, "tenant_id")
        if key in claims
    }
    if len(tenants) > 1:
        raise ValueError("Conflicting token tenants")
    return next(iter(tenants), None)


class GatewayAuthMiddleware(BaseHTTPMiddleware):
    """Populate ``request.state.jwt_claims``, ``tenant_id``, ``user_sub``; enforce auth on protected routes."""

    def __init__(
        self, app, settings: GatewayCrossCuttingSettings | None = None
    ) -> None:
        super().__init__(app)
        self._settings = settings or GatewayCrossCuttingSettings()
        from controlplane_edge.lane_access_log import install_lane_log_filter
        install_lane_log_filter()

    async def dispatch(self, request: Request, call_next) -> Response:
        from controlplane_edge.nightly import COMMANDS
        import os
        if os.environ.get('CPEDGE_NIGHTLY_RUN_CONFIG') is not None and (request.method, request.url.path) in COMMANDS:
            name = 'x-nightly-owner-signature' if request.url.path.startswith('/auth/') else 'x-nightly-controller-signature'
            values = request.headers.getlist(name)
            if len(values) != 1 or re.fullmatch('[a-f0-9]{64}', values[0]) is None:
                return JSONResponse(status_code=403, content={'detail':'Owner command refused'})
            return await call_next(request)
        if request.url.path.startswith("/api/v1/internal/") or "/internal/account-lifecycle" in request.url.path:
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        if request.method == "OPTIONS":
            return await call_next(request)

        path = request.url.path
        test_switch = (request.method == "POST" and path == "/auth/switch-tenant"
                       and api_settings.keycloak_issuer == TEST_CONTROLPLANE_ISSUER)
        delivery = signed_delivery(path, request.method)
        request.state.signed_payment_delivery = delivery
        if is_contact_lane_path(path, request.method) or delivery is not None:
            # The service owner verifies these requests independently of caller credentials.
            request.state.jwt_claims = None
            request.state.tenant_id = None
            request.state.user_sub = None
            request.state.bearer_token = None
            return await call_next(request)
        if "Authorization" in request.headers and "X-Api-Key" in request.headers:
            if test_switch:
                logging.getLogger(__name__).warning("TEST tenant switch rejected: mixed-credentials")
            return JSONResponse(
                status_code=401,
                content={"detail": "Send either Authorization or X-Api-Key, not both"},
            )
        auth_header = request.headers.get("Authorization")
        bearer: str | None = None
        if auth_header and auth_header.startswith("Bearer "):
            bearer = auth_header[7:].strip()

        if path in ENROLLMENT_PATHS:
            # Auth verifies the dedicated enrollment audience before any SEA claims exist.
            origins = request.headers.getlist("origin")
            if (request.method != "POST" or not self._settings.edge_proxy_enabled
                    or api_settings.keycloak_issuer != "https://auth.hyperme.sh/realms/controlplane"
                    or request.url.query or request.scope.get("raw_path") != path.encode()
                    or len(origins) != 1 or origins[0] not in PRODUCTION_ORIGINS
                    or any(h in request.headers for h in ("cookie", "x-tenant-id", "x-api-key"))
                    or len(request.headers.getlist("authorization")) != 1
                    or not bearer or len(bearer) > 16384
                    or not re.fullmatch(r"[A-Za-z0-9_-]+[.][A-Za-z0-9_-]+[.][A-Za-z0-9_-]+", bearer)):
                return JSONResponse(status_code=403, content={"detail": "Invalid enrollment request"})
            request.state.jwt_claims = None
            request.state.bearer_token = bearer
            request.state.user_sub = None
            request.state.tenant_id = None
            return await call_next(request)

        if (request.method == "GET" and path == TEST_SYNTHETIC_MEMBER
                and self._settings.edge_proxy_enabled
                and api_settings.keycloak_issuer == TEST_CONTROLPLANE_ISSUER
                and not request.url.query
                and request.scope.get("raw_path") == TEST_SYNTHETIC_MEMBER.encode()
                and len(request.headers.getlist("authorization")) == 1
                and bearer is not None and len(bearer) <= 16384
                and re.fullmatch(r"[A-Za-z0-9_-]+[.][A-Za-z0-9_-]+[.][A-Za-z0-9_-]+", bearer)):
            # Auth owns validation of this dedicated TEST broker and its membership.
            request.state.jwt_claims = None
            request.state.bearer_token = bearer
            request.state.user_sub = None
            request.state.tenant_id = None
            return await call_next(request)

        if closure_route(path, request.method):
            claims = await closure_claims(bearer, path) if bearer else None
            if claims is None:
                return JSONResponse(status_code=401, content={"detail": "Native account authority required"})
            request.state.jwt_claims = claims
            request.state.bearer_token = bearer
            request.state.user_sub = claims["sub"]
            request.state.tenant_id = None
            return await call_next(request)

        tid_raw = request.headers.get("x-tenant-id") or request.headers.get(
            "X-Tenant-ID"
        )
        tenant_id: uuid.UUID | None = None
        if tid_raw:
            try:
                tenant_id = uuid.UUID(str(tid_raw).strip())
            except ValueError:
                tenant_id = None

        api_key_header = request.headers.get("x-api-key") or request.headers.get(
            "X-Api-Key"
        )

        claims: dict[str, Any] | None = None
        user_sub: str | None = None

        if bearer:
            claims = await resolve_setup_claims(bearer, path, request.method)
            if claims is None:
                if test_switch:
                    claims = await resolve_bearer_claims(bearer, test_tenant_switch=True)
                else:
                    claims = await resolve_bearer_claims(bearer)
            if claims is not None:
                user_sub = str(claims.get("sub") or "") or None

        if claims is None and api_key_header and self._settings.api_keys_service_url:
            if tenant_id is None:
                if not is_public_path(path, request.method, include_signed=False):
                    return JSONResponse(
                        status_code=400,
                        content={
                            "detail": "X-Tenant-ID is required when using X-Api-Key"
                        },
                    )
            else:
                tracker = getattr(request.app.state, "api_key_failure_tracker", None)
                client_ip = request.client.host if request.client else "unknown"
                if tracker is not None and tracker.is_blocked(client_ip):
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "Too many invalid API key attempts"},
                    )
                data = await validate_api_key_remote(
                    base_url=self._settings.api_keys_service_url,
                    api_key=api_key_header.strip(),
                    tenant_id=tenant_id,
                )
                if data is None:
                    if tracker is not None:
                        tracker.record_failure(client_ip)
                    if not is_public_path(path, request.method, include_signed=False):
                        return JSONResponse(
                            status_code=401,
                            content={"detail": "Invalid API key"},
                        )
                else:
                    kid = uuid.UUID(str(data["key_id"]))
                    scopes_raw = data.get("scopes") or []
                    scopes = [str(s) for s in scopes_raw]
                    tid_u = uuid.UUID(str(data["tenant_id"]))
                    minted = mint_api_key_session_jwt(
                        key_record_id=kid,
                        tenant_id=tid_u,
                        scopes=scopes,
                        purpose=str(data.get("purpose") or "") or None,
                    )
                    bearer = minted
                    claims = await resolve_bearer_claims(minted)
                    if claims is not None:
                        user_sub = str(claims.get("sub") or "") or None

        try:
            claimed = _tenant_from_claims(claims)
            if claims and claims.get("azp") == CLIENT:
                claimed = browser_tenant(request, claims, self._settings, api_settings.keycloak_issuer, claimed)
                request.state.s3rch_browser = True
        except (ValueError, AttributeError, TypeError):
            return JSONResponse(
                status_code=403, content={"detail": "Invalid or conflicting token tenant"}
            )
        if claimed is not None:
            if tenant_id is not None and tenant_id != claimed:
                return JSONResponse(
                    status_code=403,
                    content={"detail": "X-Tenant-ID must match token tenant"},
                )
            tenant_id = claimed
        elif claims is not None:
            # Bound session/exchange JWTs carry tenant. A raw Keycloak (or
            # other) JWT must not bind X-Tenant-ID — switch-tenant first.
            tenant_id = None
            from controlplane_identity.nightly import current_binding, require_original_run
            binding = current_binding()
            if binding is not None and request.method == 'GET' and path == '/api/v1/organizations':
                try:
                    require_original_run(claims)
                    if tid_raw != binding['scope']['tenant']:raise ValueError('Foreign selection')
                    tenant_id = uuid.UUID(binding['scope']['tenant'])
                except Exception:
                    return JSONResponse(status_code=403,content={'detail':'Original tenant required'})

        request.state.jwt_claims = claims
        request.state.bearer_token = bearer
        request.state.tenant_id = tenant_id
        request.state.user_sub = user_sub

        # Payment's current-owner read uses the existing internal credential,
        # not a human session. Keep this exact method/path credential-gated at
        # the edge; Hypermesh independently verifies it and current ownership.
        # This remains a protected path for rate limiting and all other callers.
        if (
            request.method == "POST"
            and path.rstrip("/") == "/api/v1/hypermesh/host-management/ownership"
            and tenant_id is not None
            and request_has_internal_token(
                request, api_settings.hypermesh_internal_token
            )
        ):
            return await call_next(request)

        if is_public_path(path, request.method, include_signed=False):
            return await call_next(request)

        # Oracles and Plane validate the machine and assignment. Never mint user claims.
        if (claims is None and tenant_id is not None and self._settings.edge_proxy_enabled
                and fleet_verifier_route(path, request.method)
                and len(request.headers.getlist("authorization")) == 1
                and len(request.headers.getlist("x-tenant-id")) == 1
                and not api_key_header and bearer
                and re.fullmatch(r"hm_msi_[0-9a-f-]{36}\.[A-Za-z0-9_-]{43}", bearer)):
            return await call_next(request)

        if (claims is None and bearer and looks_like_site_machine_token(bearer)
                and self._settings.edge_proxy_enabled
                and site_token_route(path, request.method)):
            return await call_next(request)

        if (claims is None and bearer and re.fullmatch(r"hm_bot_[a-f0-9]{64}", bearer)
                and tenant_id is not None and self._settings.edge_proxy_enabled
                and bot_agent_route(path, request.method)):
            # This is forwarding, not authentication. Plane checks the hash,
            # bot/tenant binding, revocation, assignment and expiry on each call.
            # Keep JWT claims unset and retain ordinary rate limiting.
            return await call_next(request)

        if claims is None and bearer:
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid or missing JWT claims"},
            )
        if claims is None and not bearer:
            if test_switch:
                logging.getLogger(__name__).warning("TEST tenant switch rejected: missing-bearer")
            return JSONResponse(
                status_code=401,
                content={
                    "detail": "Authorization Bearer token or valid X-Api-Key required"
                },
            )

        return await call_next(request)
