"""JWT token validation — supports Cognito and generic OIDC issuers."""
import json
import logging
import re
import time
from typing import Any

import jwt
from jwt import algorithms as jwt_algorithms

from app.services.net_guard import safe_get

logger = logging.getLogger(__name__)

# Cache for JWKS keys: {jwks_url: (keys, fetch_time)}
_jwks_cache: dict[str, tuple[dict[str, Any], float]] = {}
JWKS_CACHE_TTL = 3600  # 1 hour


def _get_jwks(jwks_url: str) -> dict[str, Any]:
    """Fetch and cache JWKS keys from any JWKS endpoint."""
    now = time.time()
    if jwks_url in _jwks_cache:
        keys, fetch_time = _jwks_cache[jwks_url]
        if now - fetch_time < JWKS_CACHE_TTL:
            return keys

    logger.info("Fetching JWKS from %s", jwks_url)
    resp = safe_get(jwks_url, timeout=10)
    resp.raise_for_status()
    jwks = json.loads(resp.content.decode())

    _jwks_cache[jwks_url] = (jwks, now)
    return jwks


# Modified by cloudsnacks (FORK_PATCHES.md): ES256 next to RS256, for providers that sign
# with an elliptic-curve key (Kanidm does by default). The algorithm follows from the key the
# provider published, never from the token's header, so a token cannot choose how it is checked.
def _get_signing_key(jwks: dict[str, Any], kid: str) -> tuple[Any, str]:
    """Find the signing key matching the given kid, and the algorithm it signs with."""
    available_kids = [k.get("kid") for k in jwks.get("keys", [])]
    for key_data in jwks.get("keys", []):
        if key_data.get("kid") == kid:
            if key_data.get("kty") == "EC":
                if key_data.get("crv") != "P-256":
                    raise ValueError(f"Key with kid={kid} is on curve {key_data.get('crv')!r}; only P-256 (ES256) is supported")
                return jwt_algorithms.ECAlgorithm.from_jwk(key_data), "ES256"
            return jwt_algorithms.RSAAlgorithm.from_jwk(key_data), "RS256"
    raise ValueError(f"Key with kid={kid} not found in JWKS (available: {available_kids})")


_COGNITO_ISSUER = re.compile(r"https://(issuer-)?cognito-idp\.[a-z0-9-]+\.amazonaws\.com(\.cn)?/[A-Za-z0-9_-]+")


def is_cognito_issuer(issuer: str) -> bool:
    """Whether an issuer URL is that of an Amazon Cognito user pool."""
    return _COGNITO_ISSUER.fullmatch(issuer) is not None


# Modified by cloudsnacks (FORK_PATCHES.md): a Cognito access token names its app client in
# ``client_id`` and has an ``aud`` only when a resource was asked for. A Cognito ID token has the
# client as its ``aud``, so the two are told apart by ``token_use``.
def _check_cognito_access_token(claims: dict[str, Any], audience: str) -> None:
    if claims.get("token_use") != "access":
        raise jwt.InvalidTokenError("Not an access token")
    issued_to = claims["aud"] if "aud" in claims else claims.get("client_id")
    if audience not in (issued_to if isinstance(issued_to, list) else [issued_to]):
        raise jwt.InvalidAudienceError("The token was issued to another client")


def validate_token(
    token: str,
    jwks_uri: str,
    issuer: str,
    audience: str | None = None,
) -> dict[str, Any]:
    """Validate a JWT token against any OIDC-compliant JWKS endpoint.

    Args:
        token: The JWT token string
        jwks_uri: URL to the JWKS endpoint
        issuer: Expected issuer claim
        audience: Expected audience. If None, audience is not validated.

    Returns:
        Decoded token claims
    """
    unverified_header = jwt.get_unverified_header(token)
    kid = unverified_header.get("kid")
    if not kid:
        raise jwt.InvalidTokenError("Token header missing 'kid'")

    jwks = _get_jwks(jwks_uri)
    public_key, algorithm = _get_signing_key(jwks, kid)

    # Modified by cloudsnacks (FORK_PATCHES.md): Cognito's tokens are checked below.
    cognito_client = audience if audience and is_cognito_issuer(issuer) else None
    options = {}
    if audience is None or cognito_client:
        options["verify_aud"] = False

    claims = jwt.decode(
        token,
        key=public_key,
        algorithms=[algorithm],
        issuer=issuer,
        audience=None if cognito_client else audience,
        options=options,
    )
    if cognito_client:
        _check_cognito_access_token(claims, cognito_client)

    return claims


def validate_cognito_token(
    token: str,
    user_pool_id: str,
    region: str,
    client_id: str | None = None,
) -> dict[str, Any]:
    """Validate a Cognito JWT token (backward-compatible wrapper)."""
    issuer = f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}"
    jwks_uri = f"{issuer}/.well-known/jwks.json"
    return validate_token(token, jwks_uri, issuer, audience=client_id)
