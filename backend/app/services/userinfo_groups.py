"""Groups from an OpenID provider's userinfo endpoint.

Some providers (Kanidm, for one) put the group claim in the ID token and in userinfo but not in
the access token, which is what the backend sees. For those, the groups are read from the
provider's ``userinfo_endpoint`` with the same access token, and kept until the token expires.
A provider whose access tokens carry the claim never reaches this module.
"""
import hashlib
import json
import logging
import threading
import time
from typing import Any

from app.services.net_guard import safe_get
from app.services.oidc import require_https_endpoint

logger = logging.getLogger(__name__)

_ENDPOINT_TTL = 3600
_endpoints: dict[str, tuple[str | None, float]] = {}
_groups: dict[str, tuple[list[str], float]] = {}
_lock = threading.Lock()


def _userinfo_endpoint(issuer_url: str) -> str | None:
    now = time.time()
    cached = _endpoints.get(issuer_url)
    if cached and cached[1] > now:
        return cached[0]
    url = issuer_url.rstrip("/") + "/.well-known/openid-configuration"
    resp = safe_get(url, headers={"Accept": "application/json"}, timeout=10)
    resp.raise_for_status()
    endpoint = json.loads(resp.content.decode()).get("userinfo_endpoint") or None
    if endpoint:
        require_https_endpoint("userinfo_endpoint", endpoint)
    _endpoints[issuer_url] = (endpoint, now + _ENDPOINT_TTL)
    return endpoint


def groups_from_userinfo(token: str, claims: dict[str, Any], issuer_url: str, group_claim: str) -> list[str]:
    """Return the group claim from userinfo for this access token, or [] when it cannot be read.

    The answer must name the token's own subject. Failing returns no groups, so the user holds
    no scopes rather than someone else's.
    """
    key = hashlib.sha256(token.encode()).hexdigest()
    now = time.time()
    with _lock:
        cached = _groups.get(key)
        if cached and cached[1] > now:
            return cached[0]

    try:
        endpoint = _userinfo_endpoint(issuer_url)
        if not endpoint:
            logger.warning("Provider %s advertises no userinfo_endpoint; user has no groups", issuer_url)
            return []
        resp = safe_get(endpoint, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}, timeout=10)
        resp.raise_for_status()
        info = json.loads(resp.content.decode())
    except Exception as e:
        logger.warning("Reading groups from userinfo at %s failed: %s", issuer_url, e)
        return []

    if info.get("sub") != claims.get("sub"):
        logger.warning("userinfo at %s answered for another subject; user has no groups", issuer_url)
        return []

    groups = info.get(group_claim, [])
    if isinstance(groups, str):
        groups = [groups]
    expires = float(claims.get("exp") or now + 60)
    with _lock:
        for k in [k for k, (_, exp) in _groups.items() if exp <= now]:
            del _groups[k]
        _groups[key] = (groups, expires)
    return groups
