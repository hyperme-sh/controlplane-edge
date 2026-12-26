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
from controlplane_edge.s3rch import ORIGINS, STORAGE, TURN, browser_scope, media_scope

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
    monkeypatch.setenv("CPEDGE_STORAGE_SERVICE_URL", "https://storage.owner")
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


def test_cors_preflight(browser):
    for origin in [*ORIGINS, "https://unregistered.invalid"]:
        response = browser.options(TURN, headers={"Origin": origin,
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
        for extra in ({"Origin": "https://test.s3r.ch"}, {"Cookie": "a=b"}, {"X-Tenant-ID": TENANT}):
            assert client.post(path, headers={**headers, **extra}, json={}).status_code == 403
        assert route.call_count == 1
