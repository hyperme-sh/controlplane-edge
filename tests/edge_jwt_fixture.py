"""Local signed tokens for Edge tests that exercise bearer forwarding."""

from functools import cache
from types import SimpleNamespace
import time

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from controlplane_identity.security import keycloak_jwt

ISSUER = "https://edge-issuer.example.invalid/realms/edge-tests"
AUDIENCE = "edge-tests"


@cache
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def sign_edge_bearer(
    sub: str = "11111111-1111-1111-1111-111111111111",
    tenant: str | None = None,
) -> str:
    claims = {
        "sub": sub,
        "iss": ISSUER,
        "aud": AUDIENCE,
        "azp": AUDIENCE,
        "exp": int(time.time()) + 300,
    }
    if tenant is not None:
        claims["tenant_id"] = tenant
    return jwt.encode(claims, signing_key(), algorithm="RS256")


def configure_fixture_issuer(settings, monkeypatch):
    jwks_url = f"{ISSUER}/protocol/openid-connect/certs"
    monkeypatch.setattr(settings, "keycloak_issuer", ISSUER)
    monkeypatch.setattr(settings, "keycloak_jwks_url", jwks_url)
    monkeypatch.setattr(settings, "keycloak_allowed_client_ids", AUDIENCE)
    monkeypatch.setattr(settings, "keycloak_allowed_audiences", AUDIENCE)
    validator = keycloak_jwt.KeycloakJWTValidator(jwks_url, ISSUER, AUDIENCE)
    fixture_public_key = SimpleNamespace(key=signing_key().public_key())
    validator._jwks_client = SimpleNamespace(
        get_signing_key_from_jwt=lambda token: fixture_public_key,
    )
    monkeypatch.setattr(keycloak_jwt, "get_keycloak_jwt_validator", lambda: validator)
