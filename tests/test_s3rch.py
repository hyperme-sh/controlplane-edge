"""Signed browser credentials and mock upstreams only."""
import time
from uuid import uuid4

import httpx
import jwt
import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from controlplane_api.config import settings
from edge_jwt_fixture import ISSUER, signing_key

from controlplane_edge.register_cross_cutting import register_gateway_cross_cutting
from controlplane_edge.s3rch import ATTEST, EVENTS, SANDBOX, ORIGINS, STORAGE, TURN, browser_scope, media_scope

TENANT = str(uuid4())
KEY = "a" * 64 + "." + "b" * 64
MEDIA = STORAGE + "media/payloads/media_p_" + "a" * 192 + "_" + "b" * 32
PAYLOAD = MEDIA + "/ciphertext/" + "c" * 64


def auth(**changes):
    claims = dict(iss=ISSUER, aud="s3rch-web", azp="s3rch-web", typ="Bearer",
                  exp=int(time.time()) + 60, sub="member", principal=KEY, currentKey=KEY,
                  scope="storage:media:payload:write")
    token = jwt.encode({**claims, **changes}, signing_key(), algorithm="RS256")
    return {"Authorization": "Bearer " + token}


@pytest.fixture
def browser(monkeypatch, trusted_edge_issuer):
    monkeypatch.setattr(settings, "keycloak_allowed_client_ids", "s3rch-web")
    monkeypatch.setattr(settings, "keycloak_allowed_audiences", "s3rch-web")
    monkeypatch.setenv("S3RCH_SPANOPTICON_TENANT_ID", TENANT)
    monkeypatch.setenv("CPEDGE_ORACLES_SERVICE_URL", "https://oracles.owner")
    monkeypatch.setenv("CPEDGE_PAYMENTS_SERVICE_URL", "https://payments.owner")
    monkeypatch.setenv("CPEDGE_STORAGE_SERVICE_URL", "https://storage.owner")
    monkeypatch.setenv("CPEDGE_ACL_SERVICE_URL", "https://acl.owner")
    monkeypatch.setenv("CPEDGE_HYPERMESH_SERVICE_URL", "https://hm.owner")
    monkeypatch.setenv("CPEDGE_CORS_ORIGINS", ",".join(sorted(ORIGINS | {"https://portal.example"})))
    app = FastAPI()
    register_gateway_cross_cutting(app)
    with TestClient(app) as client:
        yield client


@respx.mock
def test_bound_browser_forwards_tenant_and_bounded_media(browser):
    route = respx.put("https://storage.owner" + PAYLOAD).mock(return_value=httpx.Response(201))
    headers = {**auth(), "Origin": "https://s3r.ch", "X-Media-Owner": KEY}
    response = browser.put(PAYLOAD, headers=headers, content=b"a" * 9000)
    assert response.status_code == 201
    assert response.headers["access-control-allow-origin"] == "https://s3r.ch"
    assert "access-control-allow-credentials" not in response.headers
    forwarded = route.calls[0].request
    assert forwarded.headers["x-tenant-id"] == TENANT
    assert forwarded.headers["authorization"] == headers["Authorization"]
    assert forwarded.content == b"a" * 9000
    assert browser.put(PAYLOAD.replace("/ciphertext/", "/wrap/"), headers=headers,
                       content=b"a" * 65537).status_code == 413
    assert route.call_count == 1


@pytest.mark.parametrize("change", [
    {"tenant_id": str(uuid4())}, {"scope": "storage:objects:write"}, {"typ": "ID"},
    {"purpose": "service"}, {"currentKey": ""}, {"sub": ""}, {"exp": 1},
    {"azp": "other"}, {"aud": "other"}, {"iss": "https://untrusted.invalid"},
])
@respx.mock
def test_refuses_unbound_browser(browser, change):
    assert browser.put(PAYLOAD, headers=auth(**change), content=b"x").status_code in (401, 403)


@pytest.mark.parametrize("extra", [
    {"X-Tenant-ID": str(uuid4())}, {"X-Tenant-ID": "bad"}, {"Cookie": "session=x"},
    {"Origin": "https://s3r.ch.example"},
])
def test_no_cookie_or_tenant_override(browser, extra):
    assert browser.put(PAYLOAD, headers={**auth(), **extra}, content=b"x").status_code == 403


@pytest.mark.parametrize("path", [TURN, ATTEST, *SANDBOX])
def test_cors_preflight(browser, path):
    for origin in [*ORIGINS, "https://unregistered.invalid"]:
        response = browser.options(path, headers={"Origin": origin,
            "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"})
        assert response.status_code == (200 if origin in ORIGINS else 400)
        assert "access-control-allow-credentials" not in response.headers


@pytest.mark.parametrize("method,path,expected", [
    ("POST", STORAGE + "allocations/issue", "storage:allocations:issue"),
    ("POST", STORAGE + "media/observe", "storage:media:observe"),
    ("POST", STORAGE + "media/retire", "storage:media:retire"),
    ("GET", MEDIA + "/ciphertext", "storage:media:payload:read"),
    ("PUT", MEDIA + "/ciphertext", None), ("DELETE", PAYLOAD, None),
    ("POST", STORAGE + "media/other", None),
])
def test_media_operations(method, path, expected):
    assert media_scope(method, path) == expected


def test_browser_only_has_product_routes():
    assert browser_scope("POST", TURN) == "turn:allocate"
    assert browser_scope("POST", "/api/v1/acl/sociacl/statements/forum/snapshot") == "acl:statements:read"
    assert browser_scope("POST", "/api/v1/acl/sociacl/credential-source/read") is None
    assert browser_scope("GET", STORAGE + "records/vault/private") is None
    assert browser_scope("POST", STORAGE + "tenant/configure") is None


def test_explicit_portal_keeps_credentialed_cors_policy(browser):
    headers = {"Origin": "https://portal.example", "Access-Control-Request-Method": "PUT",
               "Access-Control-Request-Headers": "x-api-key,x-tenant-id"}
    response = browser.options(PAYLOAD, headers=headers)
    assert response.status_code == 200
    assert response.headers["access-control-allow-credentials"] == "true"
    headers["Origin"] = "https://s3r.ch"
    assert browser.options(PAYLOAD, headers=headers).status_code == 400


@pytest.mark.parametrize("origin", ["https://s3r.ch", "https://www.s3r.ch"])
@pytest.mark.parametrize("path", ["/auth/sea/challenge", "/auth/sea/complete"])
@respx.mock
def test_enrollment_only_forwards_to_auth(monkeypatch, origin, path):
    monkeypatch.setattr(settings, "keycloak_issuer", "https://auth.hyperme.sh/realms/controlplane")
    monkeypatch.setenv("CPEDGE_AUTH_SERVICE_URL", "https://auth.owner")
    app = FastAPI()
    register_gateway_cross_cutting(app)
    route = respx.post("https://auth.owner" + path).mock(return_value=httpx.Response(401))
    with TestClient(app) as client:
        headers = {"Origin": origin, "Authorization": "Bearer a.b.c"}
        options = client.options(path, headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                                                "Access-Control-Request-Headers": "authorization,content-type"})
        assert options.headers["access-control-allow-origin"] == origin
        assert client.post(path, headers=headers, json={}).status_code == 401
        assert route.calls.last.request.headers["authorization"] == "Bearer a.b.c"
        json_headers = {**headers, "Content-Type": "application/json"}
        for body in (b"x" * 16385, iter([b"x" * 16384, b"x"])):
            assert client.post(path, headers=json_headers, content=body).status_code == 413
        assert client.post(path, headers=headers, content=b"{}").status_code == 415
        for extra in ({"Origin": "https://test.s3r.ch"}, {"Cookie": "a=b"}, {"X-Tenant-ID": TENANT}):
            assert client.post(path, headers={**headers, **extra}, json={}).status_code == 403
        assert route.call_count == 1


@respx.mock
def test_oracle_attestation_uses_only_bound_tenant(browser):
    route = respx.post("https://oracles.owner" + ATTEST).mock(return_value=httpx.Response(200))
    headers = {**auth(scope="oracles:attest"), "Origin": "https://test.s3r.ch"}
    assert browser.post(ATTEST, headers=headers, json={}).status_code == 200
    assert route.calls[0].request.headers["x-tenant-id"] == TENANT
    assert browser.post(ATTEST, headers=auth()).status_code == 403
    assert browser.post(ATTEST, headers=headers | {"X-Tenant-ID": TENANT}).status_code == 403
    json_headers = headers | {"Content-Type": "application/json"}
    assert browser.post(ATTEST, headers=json_headers, content=b"x" * 16385).status_code == 413
    assert browser.post(ATTEST, headers=json_headers, content=iter([b"x" * 8193] * 2)).status_code == 413
    assert browser.post(ATTEST, headers=headers, content=b"text").status_code == 415
    assert browser_scope("GET", ATTEST) is None
    assert browser_scope("POST", ATTEST + "/") is None
    assert route.call_count == 1


@pytest.mark.parametrize("path,scope", (SANDBOX | EVENTS).items())
@respx.mock
def test_paid_access_is_off_by_default(browser, path, scope):
    headers = {**auth(scope=scope), "Origin": "https://test.s3r.ch"}
    assert browser.post(path, headers=headers).status_code == 403
    assert browser_scope("GET", path) is None
    assert browser_scope("POST", "/api/v1/payments/v0/access") is None


@pytest.mark.parametrize("path,scope", (SANDBOX | EVENTS).items())
def test_sandbox_requires_test_issuer_origin_and_explicit_scope(path, scope):
    from types import SimpleNamespace
    from uuid import UUID
    from starlette.requests import Request
    from controlplane_edge.s3rch import TEST_ISSUER, browser_tenant

    config = SimpleNamespace(s3rch_tenant=UUID(TENANT), s3rch_sandbox=True, s3rch_events=True,
                             cors_origins="https://test.s3r.ch,https://s3r.ch")
    claims = dict(iss=TEST_ISSUER, aud="s3rch-web", azp="s3rch-web", typ="Bearer",
                  exp=int(time.time()) + 60, sub="member", principal=KEY, currentKey=KEY, scope=scope)

    def bind(origin, **changes):
        headers = [(b"authorization", b"Bearer fixture")]
        if origin:
            headers.append((b"origin", origin.encode()))
        request = Request(dict(type="http", method="POST", path=path, headers=headers, query_string=b""))
        return browser_tenant(request, claims | changes, config, changes.get("iss", TEST_ISSUER), None)

    assert bind("https://test.s3r.ch") == UUID(TENANT)
    for origin in (None, "https://s3r.ch"):
        with pytest.raises(ValueError):
            bind(origin)
    with pytest.raises(ValueError):
        bind("https://test.s3r.ch", iss=ISSUER)
    with pytest.raises(ValueError):
        bind("https://test.s3r.ch", scope="oracles:attest")


@pytest.mark.parametrize("operation", ["create", "rotate"])
@respx.mock
def test_squad_owner_writes_require_browser_and_statement_scope(browser, operation):
    from controlplane_edge.edge_proxy import statement_policy

    path = "/api/v1/acl/sociacl/statements/squad_A-1/" + operation
    assert statement_policy(path) is None
    assert browser_scope("GET", path) is None
    assert browser_scope("POST", path.replace("statements", "delegations")) is None
    assert browser_scope("POST", path) == "acl:statements:write"
    route = respx.post("https://acl.owner" + path).mock(return_value=httpx.Response(200, json={"ok": True}))
    assert browser.post(path, headers=auth(scope="acl:statements:read"), json={}).status_code == 403
    headers = auth(scope="acl:statements:write")
    assert browser.post(path, headers=headers, json={"rows": ["a" * 70000]}).status_code == 413
    assert browser.post(path, headers=headers, json={"rows": []}).status_code == 200
    assert len(route.calls) == 1
    assert route.calls[0].request.headers["x-tenant-id"] == TENANT


def test_only_exact_browser_event_paths_reach_events():
    from controlplane_edge.edge_routes import match_edge_route
    from controlplane_edge.aggregation_settings import OpenAPIAggregationSettings
    config = OpenAPIAggregationSettings(CPEDGE_STATIC_EVENTS_URL="https://events.owner/")
    for path, scope in EVENTS.items():
        assert browser_scope("POST", path) == scope
        assert match_edge_route(path, config).base_url == "https://events.owner"
        assert match_edge_route(path + "/extra", config) is None
    receive = "/api/v1/events/room-webhooks/receive"
    assert browser_scope("POST", receive) is None
    assert match_edge_route(receive, config) is None


@pytest.mark.parametrize("method,route", [
    ("POST", "squad/account-link/challenge"), ("POST", "squad/account-link/submit"),
    ("PUT", "squad/bot-bindings"),
    *(("POST", f"bots/00000000-0000-4000-8000-000000000001/forum/{action}") for action in ("tasks", "control", "task-status")),
])
@respx.mock
def test_squad_browser(browser, monkeypatch, method, route):
    monkeypatch.setattr("controlplane_edge.s3rch.TEST_ISSUER", ISSUER)
    path = "/api/v1/hypermesh/" + route
    assert browser_scope(method, path) == "openid"
    assert browser_scope("GET", path) is None
    assert browser_scope(method, path + "/other") is None
    origin = {"Origin": "https://test.s3r.ch"}
    preflight = origin | {"Access-Control-Request-Method": method,
                          "Access-Control-Request-Headers": "Authorization,Content-Type"}
    assert browser.options(path, headers=preflight).status_code == 200
    preflight["Access-Control-Request-Headers"] = "X-Tenant-ID"
    assert browser.options(path, headers=preflight).status_code == 400
    upstream = respx.request(method, "https://hm.owner" + path).mock(return_value=httpx.Response(200))
    headers = origin | auth(scope="openid", sub=str(uuid4()))
    assert browser.request(method, path, headers=headers, json={}).status_code == 200
    assert upstream.calls[0].request.headers["x-tenant-id"] == TENANT
    assert browser.request(method, path, headers=headers | {"X-Tenant-ID": TENANT}).status_code == 403
