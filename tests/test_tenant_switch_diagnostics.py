"""Only TEST operator logs should distinguish issuer failures."""

from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from jwt import exceptions as errors

from controlplane_edge.auth_utils import _rejection_reason
from controlplane_edge.middleware import policy
from controlplane_identity.security import keycloak_jwt


@pytest.mark.parametrize("error, label", [
    (errors.MissingRequiredClaimError("aud"), "missing-audience"),
    (errors.MissingRequiredClaimError("private"), "missing-claim"),
    (errors.InvalidAudienceError("private"), "audience"),
    (errors.InvalidIssuerError("private"), "issuer"),
    (errors.ExpiredSignatureError("private"), "expired"),
    (errors.ImmatureSignatureError("private"), "not-yet-valid"),
    (errors.InvalidSignatureError("private"), "signature"),
    (errors.InvalidAlgorithmError("private"), "algorithm"),
    (errors.PyJWKClientConnectionError("private"), "jwks-transport"),
    (errors.PyJWKClientError("private"), "jwks-key"),
    (errors.DecodeError("private"), "decode"),
    (errors.InvalidTokenError("Invalid azp: private"), "authorized-party"),
    (errors.InvalidTokenError("age confirmation required"), "age-confirmation"),
    (errors.InvalidTokenError("Original run authority required"), "run-authority"),
    (errors.InvalidTokenError("Account authorization unavailable"), "account-authority"),
    (errors.InvalidTokenError("private"), "token-policy"),
    (RuntimeError("private"), "validator-error"),
])
def test_fixed_reasons(error, label):
    assert _rejection_reason(error) == label


async def test_tenant_switch_rejection_is_private_and_scoped(monkeypatch, caplog):
    app = FastAPI()
    app.add_middleware(policy.GatewayAuthMiddleware)
    monkeypatch.setattr(policy.api_settings, "keycloak_issuer", policy.TEST_CONTROLPLANE_ISSUER)
    monkeypatch.setattr(policy.api_settings, "keycloak_jwks_url", "https://issuer.invalid/certs")
    validator = AsyncMock()
    validator.validate.side_effect = errors.InvalidAudienceError("private detail")
    monkeypatch.setattr(keycloak_jwt, "get_keycloak_jwt_validator", lambda: validator)
    path = "/auth/switch-tenant"
    headers = {"Authorization": "Bearer private-token"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        result = await client.post(path, headers=headers)
        assert result.status_code == 401
        assert result.json() == {"detail": "Invalid or missing JWT claims"}
        assert "TEST tenant switch rejected: audience" in caplog.messages
        assert "private" not in caplog.text
        assert (await client.post(path)).status_code == 401
        assert "TEST tenant switch rejected: missing-bearer" in caplog.messages
        mixed = {**headers, "X-Api-Key": "private-key"}
        assert (await client.post(path, headers=mixed)).status_code == 401
        assert "TEST tenant switch rejected: mixed-credentials" in caplog.messages
        monkeypatch.setattr(policy.api_settings, "keycloak_jwks_url", None)
        assert (await client.post(path, headers=headers)).status_code == 401
        assert "TEST tenant switch rejected: issuer-config" in caplog.messages
        caplog.clear()
        monkeypatch.setattr(policy.api_settings, "keycloak_jwks_url", "https://issuer.invalid/certs")
        await client.get(path, headers=headers)
        await client.post("/auth/scoped-session", headers=headers)
        monkeypatch.setattr(policy.api_settings, "keycloak_issuer", "https://other.invalid")
        assert (await client.post(path, headers=headers)).status_code == 401
        assert "TEST tenant switch rejected" not in caplog.text
