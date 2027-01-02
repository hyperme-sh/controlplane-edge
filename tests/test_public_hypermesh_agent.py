"""Host agent enroll / device_secret routes skip gateway JWT; browse stays tight."""

from __future__ import annotations

import uuid

import httpx
import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from controlplane_edge.public_paths import is_public_path
from controlplane_edge.register_cross_cutting import register_gateway_cross_cutting

JOB_ID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
TENANT_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
CPEDGE_AUTH_DETAIL = "Authorization Bearer token or valid X-Api-Key required"


@pytest.fixture
def agent_app(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setenv("CPEDGE_HYPERMESH_SERVICE_URL", "http://hm.agent.test")
    monkeypatch.setenv("CPEDGE_HYPERMESH_GATEWAY_SERVICE_URL", "http://hmr.agent.test")
    monkeypatch.setenv("CPEDGE_RATE_LIMIT_PER_MINUTE", "5000")
    monkeypatch.setenv("CPEDGE_AIUDITOR_SERVICE_URL", "http://aiuditor.agent.test")
    monkeypatch.setenv("CPEDGE_ORACLES_SERVICE_URL", "http://oracles.agent.test")
    import controlplane_api.config as api_config

    monkeypatch.setattr(api_config.settings, "keycloak_jwks_url", None)
    monkeypatch.setattr(api_config.settings, "keycloak_issuer", None)

    app = FastAPI(title="Gateway host agent")
    register_gateway_cross_cutting(app)
    return app


def test_hypermesh_agent_enroll_is_public_post_only() -> None:
    assert is_public_path("/api/v1/hypermesh/agent/enroll", "POST") is True
    assert is_public_path("/api/v1/hypermesh/agent/enroll/", "POST") is True
    assert is_public_path("/api/v1/hypermesh/agent/enroll", "GET") is False
    assert is_public_path("/api/v1/hypermesh/agent/enroll", "PUT") is False
    assert is_public_path("/api/v1/hypermesh/agent/enroll", "DELETE") is False


def test_hypermesh_agent_device_secret_routes_are_public() -> None:
    assert is_public_path("/api/v1/hypermesh/agent/heartbeat", "POST") is True
    assert is_public_path("/api/v1/hypermesh/agent/heartbeat/", "POST") is True
    assert is_public_path("/api/v1/hypermesh/agent/jobs", "GET") is True
    assert is_public_path("/api/v1/hypermesh/agent/jobs/", "GET") is True
    assert is_public_path(f"/api/v1/hypermesh/agent/jobs/{JOB_ID}/result", "POST") is True
    assert is_public_path(f"/api/v1/hypermesh/agent/jobs/{JOB_ID}/result/", "POST") is True
    assert is_public_path("/api/v1/hypermesh/agent/scorecard", "POST") is True
    assert is_public_path("/api/v1/hypermesh/agent/scorecard/", "POST") is True
    assert is_public_path("/api/v1/hypermesh/agent/scorecard", "GET") is False
    assert is_public_path("/api/v1/hypermesh/agent/tunnel", "GET") is True
    assert is_public_path("/api/v1/hypermesh/agent/tunnel/ack", "POST") is True
    assert is_public_path("/api/v1/hypermesh/agent/tunnel/peer", "POST") is True
    assert is_public_path("/api/v1/hypermesh/agent/tunnel/peer/", "POST") is True
    assert is_public_path("/api/v1/hypermesh/agent/tunnel/peer", "GET") is False
    assert is_public_path("/api/v1/hypermesh/agent/tunnel/peer", "PUT") is False
    assert is_public_path("/api/v1/hypermesh/agent/tunnel/peer", "DELETE") is False
    assert is_public_path("/api/v1/hypermesh/agent/updates/test", "GET") is True
    assert is_public_path("/api/v1/hypermesh/agent/updates/prod", "GET") is True
    assert is_public_path("/api/v1/hypermesh/agent/updates/prod/", "GET") is True
    assert is_public_path("/api/v1/hypermesh/agent/updates/test", "POST") is False
    assert is_public_path("/api/v1/hypermesh/agent/updates/canary", "GET") is False
    assert is_public_path("/api/v1/hypermesh/agent/updates/test/extra", "GET") is False
    assert is_public_path("/api/v1/hypermesh/agent/updates", "GET") is False


def test_hypermesh_agent_allowlist_does_not_widen_browse_or_prefix() -> None:
    assert is_public_path("/api/v1/hypermesh/catalog", "GET") is True
    assert is_public_path("/api/v1/hypermesh/classes", "GET") is True
    assert is_public_path("/api/v1/hypermesh/nodes", "GET") is True
    assert is_public_path("/api/v1/hypermesh/catalog", "POST") is False
    assert is_public_path("/api/v1/hypermesh/classes", "POST") is False
    assert is_public_path("/api/v1/hypermesh", "GET") is False
    assert is_public_path("/api/v1/hypermesh/agent", "GET") is False
    assert is_public_path("/api/v1/hypermesh/agent/enroll/extra", "POST") is False
    assert is_public_path("/api/v1/hypermesh/agent/heartbeat", "GET") is False
    assert is_public_path("/api/v1/hypermesh/agent/jobs", "POST") is False
    assert is_public_path("/api/v1/hypermesh/agent/tunnel", "POST") is False
    assert is_public_path("/api/v1/hypermesh/agent/tunnel/peer/extra", "POST") is False
    assert is_public_path("/api/v1/hypermesh/agent/not-a-listed-route", "GET") is False
    assert is_public_path("/api/v1/hypermesh/agent/not-a-listed-route", "POST") is False
    assert is_public_path(f"/api/v1/hypermesh/agent/jobs/{JOB_ID}/result", "GET") is False
    assert is_public_path("/api/v1/hypermesh/agent/jobs/not-a-uuid/result", "POST") is False
    assert is_public_path(
        f"/api/v1/hypermesh/agent/jobs/{JOB_ID}/nested/result", "POST"
    ) is False
    assert is_public_path("/api/v1/hypermesh/devices", "GET") is False
    assert is_public_path(
        f"/api/v1/hypermesh/devices/{JOB_ID}/enroll-token", "POST"
    ) is False
    assert is_public_path("/api/v1/hypermesh/leases", "POST") is False
    assert is_public_path("/api/v1/hypermesh/renter/hosts", "GET") is False
    assert is_public_path("/api/v1/hypermesh/internal/gateways", "POST") is False
    assert is_public_path("/api/v1/hypermesh/renter/chat/completions", "POST") is False


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/api/v1/hypermesh/agent/certification/sustained-result"),
    ("GET", "/api/v1/hypermesh/agent/software"),
    ("POST", "/api/v1/hypermesh/agent/software/result"),
])
@respx.mock
def test_sustained_and_software_agent_routes_forward_to_device_authority(agent_app, method, path):
    assert is_public_path(path, method)
    assert not is_public_path(path + "/extra", method)
    assert not is_public_path(path, "GET" if method == "POST" else "POST")
    owner = respx.request(method, f"http://hm.agent.test{path}").mock(
        return_value=httpx.Response(401, json={"detail": "Device credential required"}),
    )
    headers = {"Authorization": "Bearer hm_msi_fixture", "X-Tenant-ID": str(TENANT_ID)}
    with TestClient(agent_app) as client:
        result = client.request(method, path, headers=headers)

    assert result.status_code == 401
    assert result.json() == {"detail": "Device credential required"}
    assert owner.calls.last.request.headers["authorization"] == headers["Authorization"]
    assert owner.calls.last.request.headers["x-tenant-id"] == headers["X-Tenant-ID"]


def test_software_owner_routes_and_lab_soak_stay_protected(agent_app):
    with TestClient(agent_app) as client:
        assert client.post(f"/api/v1/hypermesh/devices/{JOB_ID}/software").status_code == 401
        assert client.get(f"/api/v1/hypermesh/devices/{JOB_ID}/software/{JOB_ID}").status_code == 401
        assert client.post("/api/v1/hypermesh/lab/soaks/sustained-decode").status_code == 401


@respx.mock
def test_unauthenticated_enroll_is_proxied(agent_app: FastAPI) -> None:
    """Live test-plane 401 was gateway JWT, not hypermesh-service enroll_token."""

    respx.post("http://hm.agent.test/api/v1/hypermesh/agent/enroll").mock(
        return_value=httpx.Response(
            200,
            json={
                "device_id": str(JOB_ID),
                "credential_prefix": "abcd1234",
                "device_secret": "hm_dev_secret",
                "role": "host",
            },
        )
    )
    with TestClient(agent_app) as client:
        enrolled = client.post(
            "/api/v1/hypermesh/agent/enroll",
            headers={
                "X-Tenant-ID": str(TENANT_ID),
                "Content-Type": "application/json",
            },
            json={"enroll_token": "one-time-token", "image_hash": "img-1"},
        )
    assert enrolled.status_code == 200, enrolled.text
    assert enrolled.json()["device_secret"] == "hm_dev_secret"
    assert "detail" not in enrolled.json()
    sent = respx.calls.last.request
    assert sent.headers["x-tenant-id"] == str(TENANT_ID)
    assert "authorization" not in sent.headers


@respx.mock
def test_enroll_get_still_requires_gateway_auth(agent_app: FastAPI) -> None:
    with TestClient(agent_app) as client:
        denied = client.get(
            "/api/v1/hypermesh/agent/enroll",
            headers={"X-Tenant-ID": str(TENANT_ID)},
        )
    assert denied.status_code == 401
    assert denied.json()["detail"] == CPEDGE_AUTH_DETAIL


@respx.mock
def test_device_secret_agent_routes_are_proxied(agent_app: FastAPI) -> None:
    headers = {
        "X-Tenant-ID": str(TENANT_ID),
        "Authorization": "Bearer hm_dev_not-a-jwt",
    }
    respx.post("http://hm.agent.test/api/v1/hypermesh/agent/heartbeat").mock(
        return_value=httpx.Response(200, json={"device_id": str(JOB_ID)})
    )
    respx.get("http://hm.agent.test/api/v1/hypermesh/agent/jobs").mock(
        return_value=httpx.Response(204)
    )
    respx.post(
        f"http://hm.agent.test/api/v1/hypermesh/agent/jobs/{JOB_ID}/result"
    ).mock(return_value=httpx.Response(200, json={"id": str(JOB_ID)}))
    respx.get("http://hm.agent.test/api/v1/hypermesh/agent/tunnel").mock(
        return_value=httpx.Response(204)
    )
    respx.post("http://hm.agent.test/api/v1/hypermesh/agent/tunnel/ack").mock(
        return_value=httpx.Response(200, json={"applied": True})
    )
    respx.post("http://hm.agent.test/api/v1/hypermesh/agent/tunnel/peer").mock(
        return_value=httpx.Response(200, json={"peer_public_key": "host-pub"})
    )
    respx.post("http://hm.agent.test/api/v1/hypermesh/agent/scorecard").mock(
        return_value=httpx.Response(200, json={"catalog_id": "llama-3.1-8b-q4"})
    )
    with TestClient(agent_app) as client:
        beat = client.post(
            "/api/v1/hypermesh/agent/heartbeat",
            headers=headers,
            json={"device_id": str(JOB_ID)},
        )
        jobs = client.get(
            "/api/v1/hypermesh/agent/jobs",
            headers=headers,
            params={"device_id": str(JOB_ID)},
        )
        result = client.post(
            f"/api/v1/hypermesh/agent/jobs/{JOB_ID}/result",
            headers=headers,
            json={"passed": True},
        )
        tunnel = client.get("/api/v1/hypermesh/agent/tunnel", headers=headers)
        ack = client.post(
            "/api/v1/hypermesh/agent/tunnel/ack",
            headers=headers,
            json={"applied": True},
        )
        peer = client.post(
            "/api/v1/hypermesh/agent/tunnel/peer",
            headers=headers,
            json={"peer_public_key": "host-pub"},
        )
        scorecard = client.post(
            "/api/v1/hypermesh/agent/scorecard",
            headers=headers,
            json={"device_id": str(JOB_ID), "catalog_id": "llama-3.1-8b-q4"},
        )
    assert beat.status_code == 200, beat.text
    assert jobs.status_code == 204
    assert result.status_code == 200, result.text
    assert tunnel.status_code == 204
    assert ack.status_code == 200, ack.text
    assert peer.status_code == 200, peer.text
    assert peer.json().get("detail") != "Invalid or missing JWT claims"
    assert scorecard.status_code == 200, scorecard.text
    peer_calls = [
        call.request
        for call in respx.calls
        if call.request.method == "POST"
        and call.request.url.path == "/api/v1/hypermesh/agent/tunnel/peer"
    ]
    assert len(peer_calls) == 1
    assert peer_calls[0].headers["authorization"] == "Bearer hm_dev_not-a-jwt"
    assert peer_calls[0].headers["x-tenant-id"] == str(TENANT_ID)


@respx.mock
def test_lease_and_device_mint_still_require_auth(agent_app: FastAPI) -> None:
    with TestClient(agent_app) as client:
        lease = client.post(
            "/api/v1/hypermesh/leases",
            headers={"X-Tenant-ID": str(TENANT_ID)},
            json={"kind": "p2_loaded_model"},
        )
        mint = client.post(
            f"/api/v1/hypermesh/devices/{JOB_ID}/enroll-token",
            headers={"X-Tenant-ID": str(TENANT_ID)},
            json={"role": "host"},
        )
        catalog_post = client.post(
            "/api/v1/hypermesh/catalog",
            headers={"X-Tenant-ID": str(TENANT_ID)},
            json={},
        )
    assert lease.status_code == 401
    assert mint.status_code == 401
    assert catalog_post.status_code == 401
    assert lease.json()["detail"] == CPEDGE_AUTH_DETAIL
    assert mint.json()["detail"] == CPEDGE_AUTH_DETAIL


@respx.mock
def test_tunnel_peer_non_device_bearer_is_not_a_success(agent_app: FastAPI) -> None:
    """Public agent paths skip gateway JWT and forward the bearer.

    hypermesh-service ``_require_device_auth`` rejects anything that is not
    a device secret. A garbage token and an ``hm_site_`` token must not
    receive a 2xx from this route. The edge propagates the service 401
    rather than answering success itself.
    """

    route = respx.post("http://hm.agent.test/api/v1/hypermesh/agent/tunnel/peer").mock(
        return_value=httpx.Response(401, json={"detail": "Invalid device credential"})
    )
    body = {"peer_public_key": "a" * 44}
    with TestClient(agent_app) as client:
        garbage = client.post(
            "/api/v1/hypermesh/agent/tunnel/peer",
            headers={
                "X-Tenant-ID": str(TENANT_ID),
                "Authorization": "Bearer not-a-jwt",
            },
            json=body,
        )
        site = client.post(
            "/api/v1/hypermesh/agent/tunnel/peer",
            headers={
                "X-Tenant-ID": str(TENANT_ID),
                "Authorization": "Bearer hm_site_cottage-token",
            },
            json=body,
        )
    assert garbage.status_code == 401, garbage.text
    assert site.status_code == 401, site.text
    assert not 200 <= garbage.status_code < 300
    assert not 200 <= site.status_code < 300
    assert garbage.json()["detail"] == "Invalid device credential"
    assert site.json()["detail"] == "Invalid device credential"
    assert route.call_count == 2
    assert [call.request.headers["authorization"] for call in route.calls] == [
        "Bearer not-a-jwt",
        "Bearer hm_site_cottage-token",
    ]


@respx.mock
def test_agent_update_channel_is_proxied_with_device_secret(agent_app: FastAPI) -> None:
    respx.get("http://hm.agent.test/api/v1/hypermesh/agent/updates/test").mock(
        return_value=httpx.Response(
            200,
            json={
                "channel": "test",
                "version": "0.0.0",
                "commit": "abc",
                "artifacts": [],
            },
        )
    )
    with TestClient(agent_app) as client:
        got = client.get(
            "/api/v1/hypermesh/agent/updates/test",
            headers={
                "X-Tenant-ID": str(TENANT_ID),
                "Authorization": "Bearer hm_dev_not-a-jwt",
            },
        )
        denied = client.get("/api/v1/hypermesh/agent/updates/canary")
    assert got.status_code == 200, got.text
    assert denied.status_code == 401
    sent = respx.calls.last.request
    assert sent.url.path == "/api/v1/hypermesh/agent/updates/test"
    assert sent.headers["authorization"] == "Bearer hm_dev_not-a-jwt"
    assert sent.headers["x-tenant-id"] == str(TENANT_ID)


def test_unlisted_hypermesh_agent_path_stays_non_public(agent_app: FastAPI) -> None:
    assert is_public_path("/api/v1/hypermesh/agent/not-a-listed-route", "POST") is False
    with TestClient(agent_app) as client:
        denied = client.post(
            "/api/v1/hypermesh/agent/not-a-listed-route",
            headers={
                "X-Tenant-ID": str(TENANT_ID),
                "Authorization": "Bearer hm_dev_not-a-jwt",
            },
            json={},
        )
    assert denied.status_code == 401
    assert denied.json()["detail"] == "Invalid or missing JWT claims"


@pytest.mark.parametrize("suffix", ["check", "heartbeat", "tunnel", "certification/plan",
                                    "certification/result", "certification/activation",
                                    "native-certification/plan", "native-certification/result",
                                    "qualification/plan", "qualification/result", "qualification/next"])
@respx.mock
def test_onboarding_device_routes_reach_service_verification(agent_app, suffix):
    path = "/api/v1/hypermesh/agent/onboarding/" + suffix
    route = respx.post("http://hm.agent.test" + path).mock(
        return_value=httpx.Response(401, json={"detail": "registered device required"}))
    with TestClient(agent_app) as client:
        response = client.post(path, headers={"Authorization": "Bearer hm_dev_test",
                                              "X-Tenant-ID": str(TENANT_ID)}, json={})
    assert response.status_code == 401
    assert response.json()["detail"] == "registered device required"
    assert route.call_count == 1
    assert route.calls[0].request.headers["authorization"] == "Bearer hm_dev_test"
    assert not is_public_path(path, "GET")
    assert not is_public_path(path + "/extra", "POST")
    assert not is_public_path("/api/v1/hypermesh/host-onboarding/approve-activation", "POST")

def test_resume_uses_device_auth_but_owner_approval_still_requires_jwt():
    path = "/api/v1/hypermesh/agent/onboarding/certification/resume"
    assert is_public_path(path, "POST")
    assert not is_public_path(path, "GET")
    assert not is_public_path(path + "/extra", "POST")
    assert not is_public_path("/api/v1/hypermesh/host-onboarding/approve-resume", "POST")


def test_qualification_operator_routes_require_gateway_auth():
    root = "/api/v1/hypermesh/host-qualification/runs"
    for path in (root, root + "/example", root + "/example/publish"):
        assert not is_public_path(path, "POST")
        assert not is_public_path(path, "GET")

@pytest.mark.parametrize("operation", ["bind", "token"])
@respx.mock
def test_machine_identity_proof_routes_bypass_only_gateway_jwt(agent_app, operation):
    path = f"/api/v1/hypermesh/agent/identity/{operation}"
    assert is_public_path(path, "POST")
    assert not is_public_path(path, "GET")
    assert not is_public_path(path + "/extra", "POST")
    route = respx.post("http://hm.agent.test" + path).mock(return_value=httpx.Response(401, json={"detail":"Invalid machine proof"}))
    with TestClient(agent_app) as client:
        response = client.post(path, headers={"X-Tenant-ID":str(TENANT_ID)}, json={"signature":"invalid"})
    assert route.called
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid machine proof"


def test_only_exact_aiuditor_renewal_skips_browser_auth():
    path = "/api/v1/aiuditor/machine/renew"
    assert is_public_path(path, "POST")
    assert not is_public_path(path, "GET")
    assert not is_public_path(path + "/extra", "POST")
    assert not is_public_path("/api/v1/aiuditor/machine/bind", "POST")
    assert not is_public_path("/api/v1/aiuditor/machine/revoke", "POST")


@respx.mock
def test_direct_renewal_reaches_aiuditor_without_hypermesh(agent_app):
    path = "/api/v1/aiuditor/machine/renew"
    upstream = respx.post("http://aiuditor.agent.test" + path).mock(return_value=httpx.Response(401, json={"detail":"Invalid machine proof"}))
    with TestClient(agent_app) as client:
        response = client.post(path, headers={"X-Tenant-ID":str(TENANT_ID)}, json={"signature":"invalid"})
    assert upstream.called
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid machine proof"


def test_test_lab_plane_credentials_are_method_and_environment_bound(monkeypatch):
    base = "/api/v1/hypermesh/agent/"
    paths = [base + "test-lab-controller", base + "test-lab-maintenance", base + "enroll/" + str(JOB_ID)]
    monkeypatch.setenv("CPEDGE_TEST_LAB_CONTROLLER", "true")
    monkeypatch.setenv("KEYCLOAK_ISSUER", "https://production.invalid")
    for path in paths:
        assert not is_public_path(path, "POST")
    monkeypatch.setenv("KEYCLOAK_ISSUER", "https://auth.test.hyperme.sh/realms/controlplane")
    for path in paths:
        assert is_public_path(path, "POST")
        assert not is_public_path(path, "GET")
        assert not is_public_path(path + "/extra", "POST")
    for slot in ("invalid", JOB_ID.hex, str(uuid.UUID(int=0))):
        assert not is_public_path(base + "enroll/" + slot, "POST")
    monkeypatch.delenv("CPEDGE_TEST_LAB_CONTROLLER")
    for path in paths:
        assert not is_public_path(path, "POST")


@respx.mock
def test_lab_maintenance_preserves_signed_request_and_plane_denial(agent_app, monkeypatch):
    monkeypatch.setenv("CPEDGE_TEST_LAB_CONTROLLER", "true")
    monkeypatch.setenv("KEYCLOAK_ISSUER", "https://auth.test.hyperme.sh/realms/controlplane")
    path = "/api/v1/hypermesh/agent/test-lab-maintenance"
    body = b'{"action": "acquire", "signature": "invalid"}'
    headers = {"X-Tenant-ID": str(TENANT_ID), "Content-Type": "application/json"}
    plane = respx.post("http://hm.agent.test" + path).mock(
        return_value=httpx.Response(401, json={"detail": "Invalid maintenance signature"})
    )
    with TestClient(agent_app) as client:
        response = client.post(path, headers=headers, content=body)
    sent = plane.calls.last.request
    assert sent.content == body
    assert sent.headers["x-tenant-id"] == str(TENANT_ID)
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid maintenance signature"


VERIFY = "/api/v1/oracles/fleet/verify"
MACHINE = f"Bearer hm_msi_{JOB_ID}." + "a" * 43


@respx.mock
def test_oracles_owns_machine_verification(agent_app):
    assert not is_public_path(VERIFY, "POST")
    route = respx.post("http://oracles.agent.test" + VERIFY).mock(
        return_value=httpx.Response(403, json={"detail": "assignment denied"}))
    with TestClient(agent_app) as client:
        response = client.post(VERIFY, headers={"Authorization": MACHINE, "X-Tenant-ID": str(TENANT_ID)}, json={})
    assert response.status_code == 403
    assert response.json()["detail"] == "assignment denied"
    request = route.calls[0].request
    assert request.headers["authorization"] == MACHINE
    assert request.headers["x-tenant-id"] == str(TENANT_ID)


@pytest.mark.parametrize("method,path,credential,tenant", [
    ("GET", VERIFY, MACHINE, str(TENANT_ID)),
    ("POST", VERIFY + "/extra", MACHINE, str(TENANT_ID)),
    ("POST", VERIFY, "Bearer hm_dev_test", str(TENANT_ID)),
    ("POST", VERIFY, MACHINE, ""),
    ("POST", VERIFY, MACHINE[:-1], str(TENANT_ID)),
])
@respx.mock
def test_machine_verification_is_scoped(agent_app, method, path, credential, tenant):
    with TestClient(agent_app) as client:
        response = client.request(method, path, headers={"Authorization": credential, "X-Tenant-ID": tenant})
    assert response.status_code == 401


@pytest.mark.parametrize("streamed", [False, True])
@respx.mock
def test_fleet_verification_bounds_body_before_forwarding(agent_app, streamed):
    headers = {"Authorization": MACHINE, "X-Tenant-ID": str(TENANT_ID), "Content-Type": "application/json"}
    chunks = [b"x" * 65536, b"x"]
    with TestClient(agent_app) as client:
        response = client.post(VERIFY, headers=headers, content=iter(chunks) if streamed else b"".join(chunks))
    assert response.status_code == 413
    assert not respx.calls


@pytest.fixture
def lab_reconnect(monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setenv("CPEDGE_TEST_LAB_CONTROLLER", "true")
    monkeypatch.setenv("KEYCLOAK_ISSUER", "https://auth.test.hyperme.sh/realms/controlplane")
    sleep = AsyncMock()
    monkeypatch.setattr("controlplane_edge.edge_proxy._reconnect_wait", sleep)
    return sleep


@respx.mock
def test_poll_reconnect_preserves_query_and_headers(agent_app, lab_reconnect):
    path = "/api/v1/hypermesh/agent/jobs"
    poll = respx.get("http://hm.agent.test" + path).mock(
        side_effect=[httpx.ConnectError("refused"), httpx.Response(204)])
    with TestClient(agent_app) as client:
        response = client.get(path, params={"device_id": str(JOB_ID)}, headers={"X-Tenant-ID": str(TENANT_ID)})
    assert response.status_code == 204
    assert poll.call_count == 2
    for call in poll.calls:
        assert call.request.url.params["device_id"] == str(JOB_ID)
        assert call.request.headers["X-Tenant-ID"] == str(TENANT_ID)


@respx.mock
def test_poll_recovers_when_plane_returns_on_last_connection(agent_app, lab_reconnect):
    path = "/api/v1/hypermesh/agent/jobs"
    poll = respx.get("http://hm.agent.test" + path).mock(
        side_effect=[httpx.ConnectError("refused") for _ in range(4)] + [httpx.Response(204)])
    with TestClient(agent_app) as client:
        assert client.get(path).status_code == 204
    assert poll.call_count == 5
    assert lab_reconnect.await_count == 4


@respx.mock
def test_poll_reconnect_stops_after_four_delays(agent_app, lab_reconnect):
    path = "/api/v1/hypermesh/agent/jobs"
    poll = respx.get("http://hm.agent.test" + path).mock(side_effect=httpx.ConnectError("refused"))
    with TestClient(agent_app) as client:
        assert client.get(path).status_code == 502
    assert poll.call_count == 5
    assert [call.args[0] for call in lab_reconnect.await_args_list] == [1, 2, 4, 4]


@respx.mock
@pytest.mark.parametrize("failure", [httpx.ConnectTimeout, httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError])
def test_poll_does_not_retry_other_transport_errors(agent_app, lab_reconnect, failure):
    path = "/api/v1/hypermesh/agent/jobs"
    poll = respx.get("http://hm.agent.test" + path).mock(side_effect=failure("unavailable"))
    with TestClient(agent_app) as client:
        assert client.get(path).status_code == 502
    assert poll.call_count == 1


@respx.mock
@pytest.mark.parametrize("status", [403, 502, 503])
def test_poll_forwards_upstream_status_once(agent_app, lab_reconnect, status):
    path = "/api/v1/hypermesh/agent/jobs"
    poll = respx.get("http://hm.agent.test" + path).mock(return_value=httpx.Response(status))
    with TestClient(agent_app) as client:
        assert client.get(path).status_code == status
    assert poll.call_count == 1


@respx.mock
@pytest.mark.parametrize("wait,expected", [("30", 204), ("31", 502), ("30, 30", 502)])
def test_long_poll_window_requires_fixed_host_signal(agent_app, lab_reconnect, wait, expected):
    path = "/api/v1/hypermesh/agent/jobs"
    poll = respx.get("http://hm.agent.test" + path).mock(
        side_effect=[httpx.ConnectError("starting") for _ in range(7)] + [httpx.Response(204)])
    with TestClient(agent_app) as client:
        response = client.get(path, headers={"X-Hypermesh-Poll-Wait": wait})
    assert response.status_code == expected
    delays = [1, 2, 4, 4, 5, 6, 6] if expected == 204 else [1, 2, 4, 4]
    assert [call.args[0] for call in lab_reconnect.await_args_list] == delays
    assert all("x-hypermesh-poll-wait" not in call.request.headers for call in poll.calls)


@respx.mock
def test_poll_recovery_requires_test_scope_and_exact_route(agent_app, lab_reconnect, monkeypatch):
    path = "/api/v1/hypermesh/agent/jobs"
    poll = respx.get("http://hm.agent.test" + path).mock(side_effect=httpx.ConnectError("refused"))
    result = respx.post(f"http://hm.agent.test{path}/{JOB_ID}/result").mock(side_effect=httpx.ConnectError("refused"))
    with TestClient(agent_app, headers={"X-Hypermesh-Poll-Wait": "30"}) as client:
        assert client.post(f"{path}/{JOB_ID}/result", json={}).status_code == 502
        assert client.request("GET", path, content=b"payload").status_code == 502
        monkeypatch.delenv("CPEDGE_TEST_LAB_CONTROLLER")
        assert client.get(path).status_code == 502
        monkeypatch.setenv("CPEDGE_TEST_LAB_CONTROLLER", "true")
        monkeypatch.setenv("KEYCLOAK_ISSUER", "https://auth.example.invalid")
        assert client.get(path).status_code == 502
    assert poll.call_count == 3
    assert result.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("extended", [False, True])
async def test_short_proxy_budget_does_not_start_retry(lab_reconnect, extended):
    from unittest.mock import AsyncMock

    from controlplane_edge.edge_proxy import _PollRecovery

    client = AsyncMock()
    client.send.side_effect = httpx.ConnectError("refused")
    request = httpx.Request("GET", "http://hm.agent.test/api/v1/hypermesh/agent/jobs",
                            extensions={"timeout": httpx.Timeout(0.5).as_dict(), "test_poll_wait": extended})
    with pytest.raises(httpx.ConnectError):
        await _PollRecovery(5).send(client, request, "client")
    assert client.send.await_count == 1
    lab_reconnect.assert_not_awaited()


@pytest.mark.asyncio
async def test_reconnect_spends_only_separate_client_budget(lab_reconnect):
    from unittest.mock import AsyncMock

    from controlplane_edge.edge_proxy import _PollRecovery

    policy = _PollRecovery(1)
    client = AsyncMock()
    client.send.side_effect = httpx.ConnectError("refused")
    for address, count in (("one", 2), ("one", 1), ("two", 2)):
        client.send.reset_mock()
        request = httpx.Request("GET", "http://hm.agent.test/api/v1/hypermesh/agent/jobs",
                                extensions={"timeout": httpx.Timeout(15).as_dict()})
        with pytest.raises(httpx.ConnectError):
            await policy.send(client, request, address)
        assert client.send.await_count == count


@pytest.mark.asyncio
async def test_full_reconnect_budget_keeps_the_original_attempt(lab_reconnect):
    from unittest.mock import AsyncMock

    from controlplane_edge.edge_proxy import _PollRecovery

    policy = _PollRecovery(5)
    borrowers = [object() for _ in range(policy.capacity.total_tokens)]
    for borrower in borrowers:
        policy.capacity.acquire_on_behalf_of_nowait(borrower)
    client = AsyncMock()
    client.send.side_effect = httpx.ConnectError("refused")
    request = httpx.Request("GET", "http://hm.agent.test/api/v1/hypermesh/agent/jobs")
    with pytest.raises(httpx.ConnectError):
        await policy.send(client, request, "client")
    client.send.assert_awaited_once()
    lab_reconnect.assert_not_awaited()
    for borrower in borrowers:
        policy.capacity.release_on_behalf_of(borrower)


@pytest.mark.asyncio
async def test_first_polls_leave_all_reconnect_slots_available(lab_reconnect):
    import asyncio
    from unittest.mock import AsyncMock

    from controlplane_edge.edge_proxy import _PollRecovery

    policy = _PollRecovery(5)
    entered = asyncio.Event()
    release = asyncio.Event()
    path = "http://hm.agent.test/api/v1/hypermesh/agent/jobs"

    async def slow(*args, **kwargs):
        entered.set()
        await release.wait()
        return httpx.Response(204)

    client = AsyncMock()
    client.send.side_effect = slow
    first = asyncio.create_task(policy.send(client, httpx.Request("GET", path), "one"))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        assert policy.capacity.borrowed_tokens == 0
        other = AsyncMock()
        other.send.side_effect = [httpx.ConnectError("private"), httpx.Response(204)]
        request = httpx.Request("GET", path, extensions={"timeout": httpx.Timeout(15).as_dict()})
        assert (await policy.send(other, request, "two")).status_code == 204
        assert other.send.await_count == 2
        assert policy.capacity.borrowed_tokens == 0
    finally:
        release.set()
        await first


@pytest.mark.parametrize("outcome,reason", [
    (httpx.ConnectError("private"), "attempts"),
    (httpx.ReadError("private"), "transport"),
    (httpx.ConnectTimeout("private"), "timeout"),
    (httpx.Response(502), "upstream"),
])
@respx.mock
def test_poll_failure_logs_one_bounded_reason(agent_app, lab_reconnect, caplog, outcome, reason):
    path = "/api/v1/hypermesh/agent/jobs"
    poll = respx.get("http://hm.agent.test" + path)
    if isinstance(outcome, httpx.Response):
        poll.return_value = outcome
    else:
        poll.side_effect = outcome
    with TestClient(agent_app) as client:
        assert client.get(path, params={"device_id": "private"}).status_code == 502
    messages = [record.message for record in caplog.records if "TEST job poll failure" in record.message]
    assert messages == [f"TEST job poll failure reason={reason}"]


@respx.mock
def test_opted_in_poll_recovers_connect_timeouts(agent_app, lab_reconnect):
    path = "/api/v1/hypermesh/agent/jobs"
    poll = respx.get("http://hm.agent.test" + path).mock(
        side_effect=[httpx.ConnectTimeout("starting"), httpx.ConnectTimeout("starting"),
                     httpx.ConnectError("starting"), httpx.Response(204)])
    with TestClient(agent_app) as client:
        assert client.get(path, headers={"X-Hypermesh-Poll-Wait": "30"}).status_code == 204
    assert [call.args[0] for call in lab_reconnect.await_args_list] == [1, 2, 4]
    assert all(call.request.extensions["timeout"]["connect"] <= 3 for call in poll.calls)


@respx.mock
@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout,
                                     httpx.RemoteProtocolError])
def test_opted_in_poll_stops_after_non_connect_failure(agent_app, lab_reconnect, failure):
    path = "/api/v1/hypermesh/agent/jobs"
    poll = respx.get("http://hm.agent.test" + path).mock(
        side_effect=[httpx.ConnectTimeout("starting"), failure("unavailable")])
    with TestClient(agent_app) as client:
        assert client.get(path, headers={"X-Hypermesh-Poll-Wait": "30"}).status_code == 502
    assert poll.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("extended,budget", [(False, 12), (True, 30)])
@pytest.mark.parametrize("oversleep", [False, True])
async def test_slow_connections_leave_one_final_bounded_poll(
    lab_reconnect, monkeypatch, extended, budget, oversleep
):
    from unittest.mock import AsyncMock, Mock
    from controlplane_edge import edge_proxy

    clock = Mock()
    clock.time.side_effect = [0, 1, 1, 3, budget - 3, budget if oversleep else budget - 1]
    monkeypatch.setattr(edge_proxy, "asyncio", Mock(get_running_loop=lambda: clock))
    client = AsyncMock()
    client.send.side_effect = [
        httpx.ConnectError("starting"), httpx.ConnectError("starting"), httpx.Response(204)
    ]
    request = httpx.Request("GET", "http://hm.agent.test/api/v1/hypermesh/agent/jobs",
                            extensions={"timeout": httpx.Timeout(budget).as_dict(), "test_poll_wait": extended})
    policy = edge_proxy._PollRecovery(5)
    attempt = policy._retry(client, request, "client", 0, httpx.ConnectError("initial"), budget)
    if oversleep:
        with pytest.raises(httpx.ConnectError):
            await attempt
        assert client.send.await_count == 2
    else:
        assert (await attempt).status_code == 204
        assert request.extensions["timeout"]["connect"] == 1
        assert request.extensions["timeout"]["pool"] == 1
    assert [call.args[0] for call in lab_reconnect.await_args_list] == [1, 2, 2]
