"""Shared JWT resolution for gateway HTTP and gRPC."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from controlplane_api.config import settings as api_settings

logger = logging.getLogger(__name__)


def _rejection_reason(exc: Exception) -> str:
    """Only fixed labels can reach the TEST log, including for unexpected errors."""
    from jwt import exceptions as jwt_errors

    if isinstance(exc, jwt_errors.MissingRequiredClaimError):
        return "missing-audience" if exc.claim == "aud" else "missing-claim"
    categories = (
        (jwt_errors.InvalidAudienceError, "audience"),
        (jwt_errors.InvalidIssuerError, "issuer"),
        (jwt_errors.ExpiredSignatureError, "expired"),
        (jwt_errors.ImmatureSignatureError, "not-yet-valid"),
        (jwt_errors.InvalidSignatureError, "signature"),
        (jwt_errors.InvalidAlgorithmError, "algorithm"),
        (jwt_errors.PyJWKClientConnectionError, "jwks-transport"),
        (jwt_errors.PyJWKClientError, "jwks-key"),
        (jwt_errors.DecodeError, "decode"),
    )
    for kind, reason in categories:
        if isinstance(exc, kind):
            return reason
    if isinstance(exc, jwt_errors.InvalidTokenError):
        message = str(exc)
        if message.startswith("Invalid azp:"):
            return "authorized-party"
        return {
            "age confirmation required": "age-confirmation",
            "Original run authority required": "run-authority",
            "Account authorization unavailable": "account-authority",
            "no allowed Keycloak audiences configured": "audience-config",
        }.get(message, "token-policy")
    return "validator-error"


async def resolve_bearer_claims(token: str, *, test_tenant_switch: bool = False) -> dict[str, Any] | None:
    """Return JWT claims or None if invalid."""
    if not token:
        return None
    from controlplane_identity.security.api_key_exchange_jwt import try_decode_api_key_session_jwt
    from controlplane_identity.security.tenant_session_jwt import try_decode_tenant_session_jwt

    ex = await asyncio.to_thread(try_decode_api_key_session_jwt, token)
    if ex is not None:
        return ex
    switched = await asyncio.to_thread(try_decode_tenant_session_jwt, token)
    if switched is not None:
        return switched
    if api_settings.keycloak_jwks_url and api_settings.keycloak_issuer:
        try:
            from controlplane_identity.security.keycloak_jwt import get_keycloak_jwt_validator

            return await get_keycloak_jwt_validator().validate(token)
        except Exception as exc:  # noqa: BLE001
            if test_tenant_switch:
                logger.warning("TEST tenant switch rejected: %s", _rejection_reason(exc))
            return None
    elif test_tenant_switch:
        logger.warning("TEST tenant switch rejected: issuer-config")
    return None


def resolve_bearer_claims_sync(token: str) -> dict[str, Any] | None:
    """Sync JWT resolution for gRPC servicers (no running asyncio loop)."""
    if not token:
        return None
    from controlplane_identity.security.api_key_exchange_jwt import try_decode_api_key_session_jwt
    from controlplane_identity.security.tenant_session_jwt import try_decode_tenant_session_jwt

    ex = try_decode_api_key_session_jwt(token)
    if ex is not None:
        return ex
    switched = try_decode_tenant_session_jwt(token)
    if switched is not None:
        return switched
    if api_settings.keycloak_jwks_url and api_settings.keycloak_issuer:
        try:
            from controlplane_identity.security.keycloak_jwt import get_keycloak_jwt_validator

            return get_keycloak_jwt_validator().validate_sync(token)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Keycloak JWT validation failed: %s", exc)
            return None
    return None
