"""Translate verified internal sessions for the AIuditor upstream only."""
import os

import jwt
from controlplane_identity.configuration import api_key_exchange_secrets
from controlplane_identity.security.api_key_exchange_jwt import try_decode_api_key_session_jwt
from controlplane_identity.security.tenant_session_jwt import try_decode_tenant_session_jwt


def bind_session(headers: dict[str, str]) -> bool:
    key = os.getenv("CPEDGE_AIUDITOR_SESSION_KEY")
    if key is None or "Authorization" not in headers:
        return True
    if len(key.strip()) < 32 or key in api_key_exchange_secrets():
        return False
    scheme, _, bearer = headers["Authorization"].partition(" ")
    if scheme.lower() != "bearer" or not bearer:
        return False
    claims = try_decode_api_key_session_jwt(bearer) or try_decode_tenant_session_jwt(bearer)
    if not claims:
        return False
    headers["Authorization"] = "Bearer " + jwt.encode(claims, key, algorithm="HS256")
    return True
