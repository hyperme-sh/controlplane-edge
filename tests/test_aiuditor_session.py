import secrets
import time

import jwt
import pytest
from controlplane_identity.configuration import api_key_exchange_secrets
from controlplane_identity.security.api_key_exchange_jwt import ISSUER as API
from controlplane_identity.security.tenant_session_jwt import ISSUER as SESSION

from controlplane_edge.aiuditor_session import bind_session


@pytest.mark.parametrize("issuer,kind", [(API, "api_key"), (SESSION, "tenant_session")])
@pytest.mark.asyncio
async def test_operator_session_is_one_way(monkeypatch, issuer, kind):
    source = next(iter(api_key_exchange_secrets()))
    destination = secrets.token_hex(32)
    monkeypatch.setenv("CPEDGE_AIUDITOR_SESSION_KEY", destination)
    claims = dict(sub="person", iss=issuer, exp=int(time.time()) + 60,
                  spanopticon_auth=kind, tenant_id="tenant", scopes=["read"])
    headers = {"Authorization": "Bearer " + jwt.encode(claims, source, algorithm="HS256")}
    assert await bind_session(headers)
    token = headers["Authorization"].split()[1]
    assert jwt.decode(token, destination, algorithms=["HS256"]) == claims
    with pytest.raises(jwt.InvalidSignatureError):
        jwt.decode(token, source, algorithms=["HS256"])
    assert not await bind_session(headers)


@pytest.mark.asyncio
async def test_operator_refuses_bad_input(monkeypatch):
    headers = {"Authorization": "Bearer invalid"}
    monkeypatch.delenv("CPEDGE_AIUDITOR_SESSION_KEY", raising=False)
    assert await bind_session(headers)
    for key in ("", next(iter(api_key_exchange_secrets())), secrets.token_hex(32)):
        monkeypatch.setenv("CPEDGE_AIUDITOR_SESSION_KEY", key)
        assert not await bind_session(headers)
        assert await bind_session({})


@pytest.mark.asyncio
async def test_verified_keycloak_access_token_keeps_original_signature(monkeypatch):
    async def verified(token):
        assert token == "keycloak-access"
        return {"iss": "https://issuer.example/realms/test", "sub": "user"}

    monkeypatch.setattr("controlplane_edge.aiuditor_session.resolve_bearer_claims", verified)
    monkeypatch.setenv("CPEDGE_AIUDITOR_SESSION_KEY", secrets.token_hex(32))
    headers = {"Authorization": "Bearer keycloak-access"}
    assert await bind_session(headers)
    assert headers["Authorization"] == "Bearer keycloak-access"
