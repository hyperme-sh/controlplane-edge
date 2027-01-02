"""Mount-less HTTP reverse proxy from the gateway to extracted services."""

from __future__ import annotations

import asyncio
from asyncio import sleep as _reconnect_wait
import anyio
import re
import logging
from uuid import UUID
from http.cookiejar import CookieJar, DefaultCookiePolicy

import httpx
from fastapi import FastAPI
from starlette.background import BackgroundTask
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from controlplane_edge.s3rch import ATTEST, ENROLLMENT_PATHS, EVENTS, SANDBOX, media_scope
from controlplane_edge.aiuditor_session import bind_session
from controlplane_edge.aggregation_settings import OpenAPIAggregationSettings
from controlplane_edge.group_wrap_scope import refusal as group_wrap_refusal
from controlplane_edge.group_allocation_scope import refusal as group_allocation_refusal
from controlplane_edge.edge_routes import (
    EDGE_ROUTES,
    locked_monolith_checkout_path,
    match_edge_route,
)
from controlplane_edge.edge_settings import GatewayCrossCuttingSettings

from controlplane_edge.network_genesis import PUBLIC as NETWORK_PUBLIC, enrollment_status
from controlplane_edge.public_hypermesh_agent import managed_test_lab_enabled
from controlplane_edge.rate_limiter import TenantUserRateLimiter
from controlplane_edge.public_paths import fleet_verifier_route, is_sumsub_webhook_path, is_contact_lane_path

logger = logging.getLogger(__name__)

_HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
    }
)

_STRIP_RESPONSE = frozenset(
    {
        "content-encoding",
        "content-length",
        "transfer-encoding",
        "connection",
        "keep-alive",
    }
)


class _RejectCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False


def _proxy_client(timeout: httpx.Timeout) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, cookies=CookieJar(policy=_RejectCookies()))


class _PollRecovery:
    """Only supplemental connection attempts spend this TEST budget."""

    def __init__(self, per_minute: int):
        self.addresses = TenantUserRateLimiter(per_minute=per_minute)
        self.capacity = anyio.CapacityLimiter(5)

    async def send(self, client, request: httpx.Request, address: str) -> httpx.Response:
        started = asyncio.get_running_loop().time()
        try:
            response = await self._connect(client, request, address, started)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            # The reconnect loop already recorded the limiting condition.
            raise
        except httpx.TimeoutException:
            logger.warning("TEST job poll failure reason=timeout")
            raise
        except httpx.HTTPError:
            logger.warning("TEST job poll failure reason=transport")
            raise
        if response.status_code == 502:
            logger.warning("TEST job poll failure reason=upstream")
        return response

    async def _connect(self, client, request, address, started):
        extended = request.extensions.get("test_poll_wait") is True
        if extended:
            # A disappearing Compose address must not consume the whole window.
            timeout = request.extensions["timeout"]
            budget = min(30.0, timeout["connect"])
            timeout["connect"] = min(3.0, budget)
        try:
            return await client.send(request, stream=True, follow_redirects=False)
        except (httpx.ConnectError, httpx.ConnectTimeout) as failure:
            if not extended and isinstance(failure, httpx.ConnectTimeout):
                logger.warning("TEST job poll failure reason=timeout")
                raise
            # A poll may dequeue work. Only establishment failures can retry.
            try:
                self.capacity.acquire_nowait()
            except anyio.WouldBlock:
                logger.warning("TEST job poll failure reason=capacity")
                raise failure from None
            try:
                if not extended:
                    budget = min(12.0, request.extensions["timeout"]["connect"])
                return await self._retry(client, request, address, started, failure, budget)
            finally:
                self.capacity.release()

    async def _retry(self, client, request, address, started, failure, budget):
        loop = asyncio.get_running_loop()
        # Only Hosts with a longer HTTP timeout can wait through a cold start.
        extended = request.extensions.get("test_poll_wait") is True
        deadline = started + budget
        delays = (1, 2, 4, 4, 5, 6, 6) if extended else (1, 2, 4, 4)
        for delay in delays:
            remaining = deadline - loop.time()
            if delay >= remaining:
                # Slow connection failures can consume part of the backoff
                # schedule. Keep one second each for waiting and connecting.
                if remaining < 2:
                    logger.warning("TEST job poll failure reason=deadline")
                    raise failure
                delay = remaining - 1
            if not self.addresses.allow(UUID(int=0), address):
                logger.warning("TEST job poll failure reason=rate")
                raise failure
            await _reconnect_wait(delay)
            remaining = deadline - loop.time()
            if remaining <= 0:
                logger.warning("TEST job poll failure reason=deadline")
                raise failure
            request.extensions["timeout"]["connect"] = min(3.0, remaining) if extended else remaining
            request.extensions["timeout"]["pool"] = remaining
            try:
                return await client.send(request, stream=True, follow_redirects=False)
            except (httpx.ConnectError, httpx.ConnectTimeout) as error:
                if not extended and isinstance(error, httpx.ConnectTimeout):
                    logger.warning("TEST job poll failure reason=timeout")
                    raise
                failure = error
        logger.warning("TEST job poll failure reason=attempts")
        raise failure


def _forward_request_headers(request: Request) -> dict[str, str]:
    """Copy inbound headers; prefer the gateway-minted bearer when present."""

    out: dict[str, str] = {}
    bearer = getattr(request.state, "bearer_token", None)
    for key, value in request.headers.items():
        lk = key.lower()
        if (lk in _HOP_BY_HOP or lk in {"authorization", "x-tenant-id", "x-nightly-run-grant"}
                or (lk == "x-api-key" and bearer)):
            continue
        out[key] = value

    from controlplane_edge.nightly import forwarded_grant
    grant = forwarded_grant(request)
    if grant is not None:
        out['X-Nightly-Run-Grant'] = grant

    tenant = getattr(request.state, "tenant_id", None)
    if tenant is not None:
        out["X-Tenant-ID"] = str(tenant)

    # The exchange token replaces the raw API key as the upstream authority.
    if bearer:
        out["Authorization"] = f"Bearer {bearer}"
    elif request.headers.get("authorization"):
        out["Authorization"] = request.headers["authorization"]

    client_host = request.client.host if request.client else None
    if client_host:
        out["x-forwarded-for"] = client_host
    out["x-forwarded-proto"] = request.url.scheme
    if request.url.hostname:
        out.setdefault("x-forwarded-host", request.url.hostname)
    return out


class StorageBodyError(ValueError):
    def __init__(self, status):
        self.status = status


def experiment_storage_scope(method: str, path: str) -> str | None:
    prefix = "/api/v1/storage/records/experiments/"
    if not path.startswith(prefix):
        return None
    name = path[len(prefix):]
    cache = re.fullmatch(r"(s3rch|hypermesh|portal)-cache", name)
    outbox = re.fullmatch(r"(s3rch|hypermesh|portal)-outbox-[a-f0-9]{64}", name)
    if cache and method in ("GET", "HEAD"):
        return f"storage:experiments:{cache[1]}:cache:read"
    if outbox and method in ("GET", "HEAD", "PUT"):
        operation = "write" if method == "PUT" else "read"
        return f"storage:experiments:{outbox[1]}:outbox:{operation}"
    return None


async def storage_body(request: Request) -> bytes:
    maximum = 8192
    if request.url.path.startswith("/api/v1/storage/groups/wraps/"):
        maximum = 65536 if request.method == "PUT" else 0
    if request.url.path.startswith('/api/v1/storage/replays/'):
        expiry = request.headers.getlist('x-replay-expires-at')
        if (request.headers.getlist('content-length') != ['0']
                or request.headers.getlist('transfer-encoding')
                or request.headers.getlist('content-encoding')
                or len(expiry) != 1 or not re.fullmatch('[1-9][0-9]{0,15}', expiry[0])):
            raise StorageBodyError(400)
        maximum = 0
    if request.method == 'PUT':
        if request.url.path.startswith('/api/v1/storage/media/payloads/'):
            maximum = 65536 if '/wrap/' in request.url.path else 64 * 1024 * 1024
        elif request.url.path.startswith('/api/v1/storage/objects/'):
            maximum = 64 * 1024 * 1024
        elif request.url.path.startswith('/api/v1/storage/records/'):
            maximum = 65536 if request.url.path.startswith('/api/v1/storage/records/experiments/') else 8 * 1024 * 1024
    values = request.headers.getlist('content-length')
    if len(values) != 1 or not re.fullmatch('[0-9]{1,9}', values[0]):
        # Empty GET/HEAD/DELETE requests need no declared body.
        if request.method in ('GET','HEAD','DELETE') and not values:
            expected = 0
        else:
            raise StorageBodyError(411)
    else:
        expected = int(values[0])
    if expected > maximum:
        raise StorageBodyError(413)
    if request.headers.getlist('content-encoding') not in ([], ['identity']):
        raise StorageBodyError(415)
    body = bytearray()
    async with asyncio.timeout(30):
        async for chunk in request.stream():
            if len(body) + len(chunk) > expected:
                raise StorageBodyError(413)
            body.extend(chunk)
    if len(body) != expected:
        raise StorageBodyError(400)
    return bytes(body)


_STATEMENT_PREFIX = "/api/v1/acl/sociacl/statements"
_CONTACTS_PREFIX = "/api/v1/acl/sociacl/contacts"
_GRAPH_PREFIXES = (_STATEMENT_PREFIX, "/api/v1/acl/sociacl/delegations", _CONTACTS_PREFIX)


_STATEMENT_BODY_LIMIT = 70_000
_FLOOR_POLICIES = {
    "owner-chain-floor-read": ("acl:statements:read", 2_048),
    "owner-chain-floor-advance": ("acl:statements:write", 2_048),
    "owner-chain-floors-read": ("acl:statements:read", 192 * 1024),
    "owner-chain-floors-advance": ("acl:statements:write", 192 * 1024),
}
_SQUAD_TEST_OPERATIONS = frozenset(("test-signup", "test-squad-controller", "test-squad-retirement"))


def statement_policy(path: str, *, browser: bool = False) -> tuple[str, int] | None:
    if path in {_CONTACTS_PREFIX + "/config", _CONTACTS_PREFIX + "/read"}:
        return "acl:contacts:read", _STATEMENT_BODY_LIMIT
    if path == _CONTACTS_PREFIX + "/write":
        return "acl:contacts:write", 1_400_000
    match = re.fullmatch(r"/api/v1/acl/sociacl/(statements|delegations)/([A-Za-z0-9_-]{1,128})/([a-z-]+)", path)
    if match is None:
        return None
    collection, scope, operation = match.groups()
    if browser and collection == "statements" and operation in ("create", "rotate"):
        return "acl:statements:write", _STATEMENT_BODY_LIMIT
    if operation in ("snapshot", "append"):
        access = "read" if operation == "snapshot" else "write"
        return f"acl:{collection}:{access}", _STATEMENT_BODY_LIMIT
    if collection == "statements" and scope == "s3rch-forum-agent" and operation in _SQUAD_TEST_OPERATIONS:
        return "acl:statements:test-signup", 4_096
    if (collection, scope, operation) == ("statements", "s3rch-forum-agent", "owner-chain-resolve"):
        return "acl:statements:resolve-owner-chain", 2_048
    return _FLOOR_POLICIES.get(operation) if collection == "statements" else None


async def statement_body(request: Request, *, limit: int = _STATEMENT_BODY_LIMIT) -> bytes:
    if request.headers.getlist("content-encoding") not in ([], ["identity"]):
        raise StorageBodyError(415)
    types = request.headers.getlist("content-type")
    if len(types) != 1 or types[0].split(";", 1)[0].strip().lower() != "application/json":
        raise StorageBodyError(415)
    lengths = request.headers.getlist("content-length")
    if lengths and (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,9}", lengths[0])):
        raise StorageBodyError(400)
    expected = int(lengths[0]) if lengths else None
    if expected is not None and expected > limit:
        raise StorageBodyError(413)
    body = bytearray()
    async with asyncio.timeout(1.5):
        async for chunk in request.stream():
            if len(body) + len(chunk) > limit:
                raise StorageBodyError(413)
            body.extend(chunk)
    if expected is not None and len(body) != expected:
        raise StorageBodyError(400)
    return bytes(body)


class StorageCapacityResponse(Response):
    """Keep upload memory accounted for until response cleanup completes."""
    def __init__(self, response: Response, capacity, borrower, release_tenant=None):
        super().__init__(status_code=response.status_code)
        self.raw_headers = response.raw_headers
        self._response = response
        self._capacity, self._borrower = capacity, borrower
        self._release_tenant = release_tenant

    async def __call__(self, scope, receive, send):
        try:
            await self._response(scope, receive, send)
        finally:
            # The upstream response can retain its request's upload bytes.
            self._response = None
            self._capacity.release_on_behalf_of(self._borrower)
            if self._release_tenant is not None:
                self._release_tenant()


class EdgeProxyMiddleware(BaseHTTPMiddleware):
    """Forward matched prefixes to extracted services; leave monolith routes alone."""

    def __init__(
        self,
        app,
        *,
        settings: OpenAPIAggregationSettings | None = None,
        cross: GatewayCrossCuttingSettings | None = None,
    ) -> None:
        super().__init__(app)
        self._settings = settings or OpenAPIAggregationSettings()
        self._cross = cross or GatewayCrossCuttingSettings()
        self._poll_recovery: _PollRecovery | None = None
        self._storage_capacity = anyio.CapacityLimiter(8)
        self._lane_capacity = anyio.CapacityLimiter(16)
        self._first_contact_capacity = anyio.CapacityLimiter(8)
        self._storage_tenant_capacity = {}
        self._statement_capacity = anyio.CapacityLimiter(8)
        self._statement_tenant_capacity = {}

    async def dispatch(self, request: Request, call_next) -> Response:
        # HTTPX removes dot segments before forwarding. Deny them before route
        # selection so admission and upstream routing cannot disagree.
        if any(segment in (".", "..") for segment in request.url.path.split("/")):
            return Response(status_code=400)
        match = match_edge_route(request.url.path, self._settings)
        browser = getattr(request.state, "s3rch_browser", False)
        media = match and match.prefix in ("/api/v1/storage/media", "/api/v1/storage/allocations")
        if fleet_verifier_route(request.url.path, request.method):
            return await self._dispatch(request, call_next, statement_limit=65536)
        if media and not media_scope(request.method, request.url.path):
            return Response(status_code=404)
        # ASGI already decoded the path once. Do not let a second upstream
        # decoding turn escaped delimiters into a different ACL route.
        if match and match.service_id == "acl" and "%" in request.url.path:
            return Response(status_code=400)
        if match and match.service_id == "acl" and request.url.path.startswith(_GRAPH_PREFIXES):
            policy = statement_policy(request.url.path, browser=browser)
            if policy is None:
                return Response(status_code=404)
            required, body_limit = policy
            if request.method != "POST":
                return Response(status_code=405, headers={"Allow": "POST"})
            claims = getattr(request.state, "jwt_claims", None) or {}
            scopes = claims.get("scope")
            tenant = getattr(request.state, "tenant_id", None)
            if (tenant is None or (not browser and claims.get("azp") != "controlplane-api-key")
                    or not isinstance(scopes, str) or required not in scopes.split()):
                return Response(status_code=403)
            return await self._bounded_json(request, call_next, tenant, body_limit)
        if request.url.path in ENROLLMENT_PATHS:
            # Auth has not verified the subject yet. Share one fixed capacity bucket.
            return await self._bounded_json(request, call_next, "sea-enrollment", 16384)
        if request.url.path in EVENTS:
            if not browser or request.method != "POST":
                return Response(status_code=403)
            return await self._bounded_json(request, call_next, request.state.tenant_id, 4096)
        if browser and request.url.path in (ATTEST, *SANDBOX):
            return await self._bounded_json(request, call_next, request.state.tenant_id, 16384)
        if match and match.service_id == 'storage' and request.url.path.startswith('/api/v1/storage/groups/wraps'):
            status=group_wrap_refusal(request.method,request.url.path,getattr(request.state,'jwt_claims',None))
            if status is not None:
                return Response(status_code=status,headers={'Allow':'GET, PUT'} if status==405 else {})
        if match and match.service_id == 'storage' and request.url.path.startswith('/api/v1/storage/group-allocations/'):
            status = group_allocation_refusal(request.method,request.url.path,getattr(request.state,'jwt_claims',None))
            if status is not None:
                return Response(status_code=status,headers={'Allow':'POST'} if status==405 else {})
        if match and match.service_id == 'storage' and request.url.path.startswith('/api/v1/storage/replays'):
            if request.method != 'POST':
                return Response(status_code=405, headers={'Allow': 'POST'})
            claims = getattr(request.state, 'jwt_claims', None) or {}
            scopes = claims.get('scope')
            if (claims.get('azp') != 'controlplane-api-key' or not isinstance(scopes, str)
                    or 'storage:replays:consume' not in scopes.split()):
                return Response(status_code=403)
        if match and match.service_id == 'storage' and request.url.path.startswith('/api/v1/storage/records/experiments/'):
            required = experiment_storage_scope(request.method, request.url.path)
            claims = getattr(request.state, 'jwt_claims', None) or {}
            scopes = claims.get('scope')
            if (required is None or claims.get('azp') != 'controlplane-api-key'
                    or not isinstance(scopes, str) or required not in scopes.split()):
                return Response(status_code=403)
        vault_prefix = '/api/v1/storage/records/vault/'
        if match and match.service_id == 'storage' and request.url.path.startswith(vault_prefix):
            if request.method not in ('GET', 'PUT') or not re.fullmatch(r'[0-9a-f]{64}', request.url.path[len(vault_prefix):]):
                return Response(status_code=404)
            required = 'storage:vault:read' if request.method == 'GET' else 'storage:vault:write'
            claims = getattr(request.state, 'jwt_claims', None) or {}
            scopes = claims.get('scope')
            if (claims.get('azp') != 'controlplane-api-key'
                    or not isinstance(scopes, str) or required not in scopes.split()):
                return Response(status_code=403)
        if match and is_contact_lane_path(request.url.path, request.method):
            capacity = self._first_contact_capacity if "/first-contact/" in request.url.path else self._lane_capacity
            borrower = object()
            try:
                capacity.acquire_on_behalf_of_nowait(borrower)
            except anyio.WouldBlock:
                return Response(status_code=429, headers={"Retry-After": "1"})
            try:
                response = await self._dispatch(request, call_next)
                return StorageCapacityResponse(response, capacity, borrower)
            except BaseException:
                capacity.release_on_behalf_of(borrower)
                raise
        if (match and match.service_id == 'storage' and
                (media or (request.method == 'PUT' and request.url.path.startswith(('/api/v1/storage/objects/', '/api/v1/storage/records/')))
                 or request.url.path.startswith('/api/v1/storage/groups/wraps/'))):
            # Object and record uploads share bounded capacity; administrative
            # bodies remain limited to 8 KiB.
            family = "records" if request.url.path.startswith("/api/v1/storage/records/") else "objects"
            if request.url.path.startswith("/api/v1/storage/records/media/"):
                family = "media"
            elif request.url.path.startswith(vault_prefix):
                family = "vault"
            required = experiment_storage_scope(request.method, request.url.path) if request.url.path.startswith("/api/v1/storage/records/experiments/") else f"storage:{family}:write"
            if media:
                required = media_scope(request.method, request.url.path)
            elif request.url.path.startswith('/api/v1/storage/groups/wraps/'):
                required='storage:groups:wraps:'+('read' if request.method=='GET' else 'write')
            claims = getattr(request.state, "jwt_claims", None) or {}
            scopes = claims.get("scope")
            if ((not browser and claims.get("azp") != "controlplane-api-key")
                    or not isinstance(scopes, str)
                    or required not in scopes.split()):
                return Response(status_code=403)
            borrower = object()
            tenant = str(getattr(request.state, "tenant_id", None))
            capacity = self._storage_tenant_capacity.setdefault(tenant, anyio.CapacityLimiter(2))
            try:
                capacity.acquire_on_behalf_of_nowait(borrower)
            except anyio.WouldBlock:
                return Response(status_code=429, headers={"Retry-After": "1"})

            def release_tenant():
                capacity.release_on_behalf_of(borrower)
                if not capacity.borrowed_tokens:
                    self._storage_tenant_capacity.pop(tenant, None)

            acquired = False
            try:
                with anyio.fail_after(120):
                    await self._storage_capacity.acquire_on_behalf_of(borrower)
                    acquired = True
                    response = await self._dispatch(request, call_next)
                return StorageCapacityResponse(response, self._storage_capacity, borrower, release_tenant)
            except BaseException as error:
                if acquired:
                    self._storage_capacity.release_on_behalf_of(borrower)
                release_tenant()
                if isinstance(error, TimeoutError):
                    return Response(status_code=408)
                raise
        return await self._dispatch(request, call_next)

    async def _bounded_json(self, request, call_next, tenant, body_limit):
        tenant = str(tenant)
        capacity = self._statement_tenant_capacity.setdefault(tenant, anyio.CapacityLimiter(2))
        borrower = object()
        try:
            capacity.acquire_on_behalf_of_nowait(borrower)
        except anyio.WouldBlock:
            return Response(status_code=429, headers={"Retry-After": "1"})

        def release_tenant():
            capacity.release_on_behalf_of(borrower)
            if not capacity.borrowed_tokens:
                self._statement_tenant_capacity.pop(tenant, None)

        try:
            self._statement_capacity.acquire_on_behalf_of_nowait(borrower)
        except anyio.WouldBlock:
            release_tenant()
            return Response(status_code=429, headers={"Retry-After": "1"})
        try:
            response = await self._dispatch(request, call_next, statement_limit=body_limit)
            return StorageCapacityResponse(response, self._statement_capacity, borrower, release_tenant)
        except BaseException:
            self._statement_capacity.release_on_behalf_of(borrower)
            release_tenant()
            raise

    async def _dispatch(self, request: Request, call_next, *, statement_limit: int | None = None) -> Response:
        if locked_monolith_checkout_path(request.url.path):
            return JSONResponse(
                status_code=410,
                content={
                    "detail": (
                        "Card checkout is gone. Leases are paid in USDC "
                        "through /api/v1/payments/usdc/lease-payments"
                    ),
                },
            )
        if not self._cross.edge_proxy_enabled:
            return await call_next(request)

        match = match_edge_route(request.url.path, self._settings)
        if match is None:
            return await call_next(request)

        if not match.base_url:
            return JSONResponse(
                status_code=503,
                content={
                    "detail": "upstream not configured",
                    "service": match.service_id,
                },
            )

        target = match.base_url + request.url.path
        if request.url.query:
            target = f"{target}?{request.url.query}"

        from controlplane_edge.nightly import COMMANDS
        delivery = getattr(request.state, "signed_payment_delivery", None)
        network = NETWORK_PUBLIC.get((request.method, request.url.path))
        if network:
            if request.scope.get("raw_path", request.url.path.encode()) != request.url.path.encode():
                return Response(status_code=400)
            headers = {}
            body = b""
            if request.method == "PUT":
                try:
                    body = await statement_body(request, limit=16384)
                except StorageBodyError as exc:
                    return Response(status_code=exc.status)
                except TimeoutError:
                    return Response(status_code=408)
                headers = {"Content-Type": "application/json"}
        elif (request.method, request.url.path) in COMMANDS:
            payload = bytearray()
            async with asyncio.timeout(12):
                async for chunk in request.stream():
                    payload.extend(chunk)
                    if len(payload) > 16384:
                        return Response(status_code=413)
            body = bytes(payload)
            name = 'x-nightly-owner-signature' if match.service_id == 'auth' else 'x-nightly-controller-signature'
            headers = {'Content-Type':'application/json', name:request.headers.get(name,'')}
        elif delivery is not None or is_sumsub_webhook_path(request.url.path, request.method):
            headers = {}
            signature_headers = ("x-payload-digest-alg", "x-payload-digest")
            limit = 65536
            if delivery is not None:
                headers["Content-Type"] = "application/json"
                signature_headers = (delivery.signature_header,)
                limit = delivery.max_body_bytes
            for name in signature_headers:
                values = request.headers.getlist(name)
                if len(values) != 1 or (delivery is not None and not values[0].strip()):
                    return Response(status_code=401)
                headers[name] = values[0]
            if request.headers.getlist("content-encoding") not in ([], ["identity"]):
                return Response(status_code=415)
            payload = bytearray()
            try:
                async with asyncio.timeout(5):
                    async for chunk in request.stream():
                        if len(payload) + len(chunk) > limit:
                            return Response(status_code=413)
                        payload.extend(chunk)
            except TimeoutError:
                return Response(status_code=408)
            body = bytes(payload)
        elif is_contact_lane_path(request.url.path, request.method):
            # Do not forward identity headers/cookies or buffer an unbounded body
            # before the ACL service can apply its ciphertext size limit.
            headers = {"Content-Type": request.headers.get("content-type", "")}
            if request.headers.getlist("content-encoding") not in ([], ["identity"]):
                return Response(status_code=415)
            payload = bytearray()
            try:
                async with asyncio.timeout(30):
                    async for chunk in request.stream():
                        if len(payload) + len(chunk) > (8192 if "/first-contact/" in request.url.path else 65536):
                            return Response(status_code=413)
                        payload.extend(chunk)
            except TimeoutError:
                return Response(status_code=408)
            body = bytes(payload)
        elif statement_limit is not None:
            try:
                body = await statement_body(request, limit=statement_limit)
            except StorageBodyError as exc:
                return Response(status_code=exc.status)
            except TimeoutError:
                return Response(status_code=408)
            headers = _forward_request_headers(request)
        elif match.service_id == 'storage':
            try:
                body = await storage_body(request)
            except StorageBodyError as exc:
                return Response(status_code=exc.status)
            except TimeoutError:
                return Response(status_code=408)
            headers = _forward_request_headers(request)
        else:
            body = await request.body()
            headers = _forward_request_headers(request)
        if match.service_id == "aiuditor" and not await bind_session(headers):
            return Response(status_code=401)
        timeout = httpx.Timeout(self._cross.proxy_timeout_s)
        client = getattr(request.app.state, "edge_proxy_client", None)
        own_client = False
        if client is None:
            client = _proxy_client(timeout)
            own_client = True

        if network and request.method == "PUT":
            status = await enrollment_status(client, match.base_url, network, body)
            if status != 200:
                if own_client:
                    await client.aclose()
                return Response(status_code=status)

        # Streamed, so token-by-token chat completions reach the caller as they
        # are produced instead of being held until the upstream is done.
        upstream_request = httpx.Request(
            request.method,
            target,
            headers=headers,
            content=body,
            extensions={"timeout": timeout.as_dict()},
        )
        try:
            if (match.service_id == "hypermesh" and request.method == "GET"
                    and request.url.path == "/api/v1/hypermesh/agent/jobs"
                    and not body and managed_test_lab_enabled()):
                upstream_request.headers.pop("x-hypermesh-poll-wait", None)
                if request.headers.getlist("x-hypermesh-poll-wait") == ["30"]:
                    upstream_request.extensions["test_poll_wait"] = True
                if self._poll_recovery is None:
                    self._poll_recovery = _PollRecovery(self._cross.gateway_rate_limit_per_minute)
                address = request.client.host if request.client else "unknown"
                upstream = await self._poll_recovery.send(client, upstream_request, address)
            else:
                upstream = await client.send(upstream_request, stream=True, follow_redirects=False)
        except httpx.HTTPError as exc:
            logger.warning(
                "edge proxy upstream error service=%s: %s",
                match.service_id,
                type(exc).__name__,
            )
            if own_client:
                await client.aclose()
            return JSONResponse(
                status_code=502,
                content={
                    "detail": "upstream unreachable",
                    "service": match.service_id,
                },
            )

        async def _release() -> None:
            await upstream.aclose()
            if own_client:
                await client.aclose()

        response = StreamingResponse(
            # Decoded, because content-encoding is stripped from the response.
            upstream.aiter_bytes(),
            status_code=upstream.status_code,
            background=BackgroundTask(_release),
        )
        # Keep repeated fields separate, especially Set-Cookie's Expires commas.
        # ASGI response header names are lowercase; values remain original bytes.
        response.raw_headers = [
            (name.lower(), value) for name, value in upstream.headers.raw
            if name.decode("latin-1").lower() not in _STRIP_RESPONSE
        ]
        return response


def register_edge_proxy(app: FastAPI) -> None:
    """Install the edge proxy as the innermost gateway middleware."""

    settings = OpenAPIAggregationSettings()
    cross = GatewayCrossCuttingSettings()
    timeout = httpx.Timeout(cross.proxy_timeout_s)
    app.state.edge_proxy_client = _proxy_client(timeout)
    app.add_middleware(EdgeProxyMiddleware, settings=settings, cross=cross)
    logger.info(
        "Gateway edge proxy registered (enabled=%s, routes=%s)",
        cross.edge_proxy_enabled,
        ",".join(r.prefix for r in EDGE_ROUTES),
    )
