"""Translate verified internal sessions for the AIuditor upstream only."""
import os

import jwt
from controlplane_identity.configuration import api_key_exchange_secrets
from controlplane_identity.security.api_key_exchange_jwt import ISSUER as API_ISSUER
from controlplane_identity.security.tenant_session_jwt import ISSUER as SESSION_ISSUER

from controlplane_edge.auth_utils import resolve_bearer_claims


async def bind_session(headers: dict[str, str]) -> bool:
    key = os.getenv("CPEDGE_AIUDITOR_SESSION_KEY")
    if key is None or "Authorization" not in headers:
        return True
    if len(key.strip()) < 32 or key in api_key_exchange_secrets():
        return False
    scheme, _, bearer = headers["Authorization"].partition(" ")
    if scheme.lower() != "bearer" or not bearer:
        return False
    claims = await resolve_bearer_claims(bearer)
    if not claims:
        return False
    if claims.get("iss") not in (API_ISSUER, SESSION_ISSUER):
        # Keycloak access tokens use independent public-key verification.
        return True
    headers["Authorization"] = "Bearer " + jwt.encode(claims, key, algorithm="HS256")
    return True
