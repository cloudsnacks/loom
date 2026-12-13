"""Tests for the login identity provider taken from the environment."""

import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models.identity_provider import IdentityProvider
from app.services.idp_config import IdPConfigError, apply_configured_idp
from app.services.oidc import OIDCDiscoveryError

ISSUER = "https://id.example.com/realms/kattle"
DISCOVERY = {
    "jwks_uri": f"{ISSUER}/certs",
    "authorization_endpoint": f"{ISSUER}/auth",
    "token_endpoint": f"{ISSUER}/token",
    "end_session_endpoint": f"{ISSUER}/logout",
    "scopes_supported": ["openid"],
    "issuer": ISSUER,
}
ENV = {
    "LOOM_OIDC_ISSUER_URL": ISSUER,
    "LOOM_OIDC_CLIENT_ID": "kattle",
    "LOOM_OIDC_GROUP_MAPPINGS": '{"admins": ["t-admin", "g-admins-super"]}',
}


class ConfiguredIdPTest(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)

    def _apply(self, env: dict[str, str], discovery=DISCOVERY) -> IdentityProvider | None:
        side_effect = discovery if isinstance(discovery, Exception) else None
        with patch.dict("os.environ", env), patch(
            "app.services.idp_config.fetch_discovery", return_value=discovery, side_effect=side_effect,
        ):
            return apply_configured_idp(self.db)

    def test_nothing_configured_changes_nothing(self) -> None:
        self.assertIsNone(self._apply({}))
        self.assertEqual(self.db.query(IdentityProvider).count(), 0)

    def test_the_configured_provider_becomes_the_active_one(self) -> None:
        self.db.add(IdentityProvider(name="by-hand", provider_type="okta", issuer_url="https://o", client_id="c", status="active"))
        self.db.commit()

        idp = self._apply(ENV)
        self.assertEqual(
            (idp.name, idp.provider_type, idp.client_type, idp.group_claim_path, idp.status),
            ("configured", "generic_oidc", "public", "groups", "active"),
        )
        self.assertEqual(idp.jwks_uri, DISCOVERY["jwks_uri"])
        self.assertEqual(idp.end_session_endpoint, DISCOVERY["end_session_endpoint"])
        self.assertEqual(idp.get_group_mappings(), {"admins": ["t-admin", "g-admins-super"]})
        active = self.db.query(IdentityProvider).filter(IdentityProvider.status == "active").all()
        self.assertEqual([i.name for i in active], ["configured"])

    def test_configuration_wins_over_what_the_row_held(self) -> None:
        self._apply(ENV)
        idp = self._apply({**ENV, "LOOM_OIDC_CLIENT_ID": "other", "LOOM_OIDC_GROUP_CLAIM": "roles"})
        self.assertEqual((idp.client_id, idp.group_claim_path), ("other", "roles"))
        self.assertEqual(self.db.query(IdentityProvider).count(), 1)

    def test_a_configured_end_session_endpoint_is_used(self) -> None:
        discovery = {k: v for k, v in DISCOVERY.items() if k != "end_session_endpoint"}
        self.assertIsNone(self._apply(ENV, discovery).end_session_endpoint)
        idp = self._apply({**ENV, "LOOM_OIDC_END_SESSION_ENDPOINT": "https://id.example.com/ui/logout"}, discovery)
        self.assertEqual(idp.end_session_endpoint, "https://id.example.com/ui/logout")

    def test_an_end_session_endpoint_that_is_not_https_is_refused(self) -> None:
        with self.assertRaises(IdPConfigError):
            self._apply({**ENV, "LOOM_OIDC_END_SESSION_ENDPOINT": "javascript:alert(1)"})

    def test_half_or_malformed_configuration_is_refused(self) -> None:
        with self.assertRaises(IdPConfigError):
            self._apply({"LOOM_OIDC_ISSUER_URL": ISSUER})
        for mappings in ("{not json", '["admins"]', '{"admins": "t-admin"}'):
            with self.assertRaises(IdPConfigError):
                self._apply({**ENV, "LOOM_OIDC_GROUP_MAPPINGS": mappings})
        self.assertEqual(self.db.query(IdentityProvider).count(), 0)

    def test_failed_discovery_stops_a_first_start_but_not_a_later_one(self) -> None:
        down = OIDCDiscoveryError("unreachable")
        with self.assertRaises(IdPConfigError):
            self._apply(ENV, discovery=down)
        self.assertEqual(self.db.query(IdentityProvider).count(), 0)

        self._apply(ENV)
        idp = self._apply(ENV, discovery=down)
        self.assertEqual(idp.jwks_uri, DISCOVERY["jwks_uri"])
