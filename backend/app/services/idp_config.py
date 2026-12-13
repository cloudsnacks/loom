"""The login identity provider, from configuration.

An installation that is not set up by hand names its OIDC provider in the
environment. At startup that provider is written to ``identity_providers``
and made the active one, so nobody has to sign in before sign-in exists.
Configuration is the source of truth for that row: a change made to it in
the settings UI lasts until the next start.

Only a public client (authorization code with PKCE) can be configured here;
a client secret is stored through the settings UI.

``LOOM_OIDC_END_SESSION_ENDPOINT`` names where signing out sends the browser when
the provider's discovery document names no ``end_session_endpoint`` (Kanidm's is
``https://<host>/ui/logout``). It wins over discovery when both are there.
"""

from __future__ import annotations

import json
import logging
import os

from sqlalchemy.orm import Session

from app.models.identity_provider import IdentityProvider
from app.services.oidc import OIDCDiscoveryError, fetch_discovery, require_https_endpoint

logger = logging.getLogger(__name__)

ISSUER_ENV = "LOOM_OIDC_ISSUER_URL"
CLIENT_ID_ENV = "LOOM_OIDC_CLIENT_ID"
NAME_ENV = "LOOM_OIDC_NAME"
PROVIDER_TYPE_ENV = "LOOM_OIDC_PROVIDER_TYPE"
SCOPES_ENV = "LOOM_OIDC_SCOPES"
AUDIENCE_ENV = "LOOM_OIDC_AUDIENCE"
GROUP_CLAIM_ENV = "LOOM_OIDC_GROUP_CLAIM"
GROUP_MAPPINGS_ENV = "LOOM_OIDC_GROUP_MAPPINGS"
END_SESSION_ENV = "LOOM_OIDC_END_SESSION_ENDPOINT"

DEFAULT_NAME = "configured"


class IdPConfigError(ValueError):
    """The identity provider settings in the environment cannot be used."""


def _group_mappings() -> dict[str, list[str]]:
    raw = os.getenv(GROUP_MAPPINGS_ENV, "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError as e:
        raise IdPConfigError(f"{GROUP_MAPPINGS_ENV} is not valid JSON: {e}") from e
    if not isinstance(parsed, dict) or not all(
        isinstance(groups, list) and all(isinstance(g, str) for g in groups) for groups in parsed.values()
    ):
        raise IdPConfigError(f"{GROUP_MAPPINGS_ENV} must be a JSON object of group name to list of group names")
    return parsed


def apply_configured_idp(db: Session) -> IdentityProvider | None:
    """Write the configured provider to the database and make it the active one.

    Returns None when none is configured. Raises ``IdPConfigError`` when the
    settings are incomplete, or when discovery fails and the row has no
    endpoints from an earlier start to fall back on.
    """
    issuer = os.getenv(ISSUER_ENV, "").strip()
    client_id = os.getenv(CLIENT_ID_ENV, "").strip()
    if not issuer and not client_id:
        return None
    if not issuer or not client_id:
        raise IdPConfigError(f"{ISSUER_ENV} and {CLIENT_ID_ENV} must be set together")
    mappings = _group_mappings()
    end_session = os.getenv(END_SESSION_ENV, "").strip() or None
    if end_session:
        try:
            require_https_endpoint(END_SESSION_ENV, end_session)
        except OIDCDiscoveryError as e:
            raise IdPConfigError(str(e)) from e

    name = os.getenv(NAME_ENV, "").strip() or DEFAULT_NAME
    idp = db.query(IdentityProvider).filter(IdentityProvider.name == name).first()
    if idp is None:
        idp = IdentityProvider(name=name)
        db.add(idp)
    idp.provider_type = os.getenv(PROVIDER_TYPE_ENV, "").strip() or "generic_oidc"
    idp.issuer_url = issuer
    idp.client_id = client_id
    idp.client_type = "public"
    idp.scopes = os.getenv(SCOPES_ENV, "").strip() or None
    idp.audience = os.getenv(AUDIENCE_ENV, "").strip() or None
    idp.group_claim_path = os.getenv(GROUP_CLAIM_ENV, "").strip() or "groups"
    idp.set_group_mappings(mappings)
    idp.status = "active"

    try:
        discovery = fetch_discovery(issuer)
    except OIDCDiscoveryError as e:
        if not idp.jwks_uri:
            db.rollback()
            raise IdPConfigError(f"Discovery failed for the configured identity provider {issuer}: {e}") from e
        logger.warning("Discovery failed for %s; keeping the endpoints from an earlier start: %s", issuer, e)
    else:
        idp.jwks_uri = discovery["jwks_uri"]
        idp.authorization_endpoint = discovery["authorization_endpoint"]
        idp.token_endpoint = discovery["token_endpoint"]
        idp.end_session_endpoint = discovery.get("end_session_endpoint")
        idp.discovery_scopes = json.dumps(discovery.get("scopes_supported", []))

    if end_session:
        idp.end_session_endpoint = end_session

    for other in db.query(IdentityProvider).filter(IdentityProvider.status == "active", IdentityProvider.name != name):
        other.status = "inactive"
    db.commit()

    from app.dependencies.auth import invalidate_idp_cache

    invalidate_idp_cache()
    logger.info("Identity provider %r (%s) is active, from configuration", name, issuer)
    return idp
