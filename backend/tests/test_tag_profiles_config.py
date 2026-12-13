"""Tests for tag profiles taken from the environment."""

import json
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, _seed_default_tags, _seed_demo_tag_profiles
from app.models.tag_profile import TagProfile
from app.services.tag_profiles_config import TagProfilesConfigError, apply_configured_tag_profiles

SAM = {"loom:group": "platform", "loom:application": "kattle", "loom:owner": "sam"}


class ConfiguredTagProfilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        _seed_default_tags(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.addCleanup(self.db.close)

    def _apply(self, value: str | None) -> bool:
        with patch.dict("os.environ", {"LOOM_TAG_PROFILES": value or ""}):
            return apply_configured_tag_profiles(self.db)

    def _profiles(self) -> dict[str, dict[str, str]]:
        self.db.expire_all()
        return {p.name: p.get_tags() for p in self.db.query(TagProfile).all()}

    def test_nothing_configured_leaves_the_demo_seed_to_the_caller(self) -> None:
        self.assertFalse(self._apply(None))
        self.assertEqual(self._profiles(), {})

    def test_configured_profiles_replace_the_demo_ones(self) -> None:
        _seed_demo_tag_profiles(self.engine)
        self.assertTrue(self._apply(json.dumps({"sam": SAM})))
        self.assertEqual(self._profiles(), {"sam": SAM})

    def test_configuration_wins_over_an_edit_and_leaves_other_profiles_alone(self) -> None:
        self._apply(json.dumps({"sam": SAM}))
        self.db.query(TagProfile).filter(TagProfile.name == "sam").one().set_tags({**SAM, "loom:owner": "x"})
        other = TagProfile(name="ops")
        other.set_tags({**SAM, "loom:owner": "ops"})
        self.db.add(other)
        self.db.commit()

        self._apply(json.dumps({"sam": SAM}))
        profiles = self._profiles()
        self.assertEqual(profiles["sam"], SAM)
        self.assertEqual(profiles["ops"]["loom:owner"], "ops")

    def test_a_profile_without_a_required_tag_is_refused(self) -> None:
        with self.assertRaisesRegex(TagProfilesConfigError, "loom:owner"):
            self._apply(json.dumps({"sam": {"loom:group": "platform", "loom:application": "kattle"}}))
        self.assertEqual(self._profiles(), {})

    def test_malformed_configuration_is_refused(self) -> None:
        for value in ("not json", '["sam"]', '{"sam": {"loom:group": 1}}'):
            with self.subTest(value=value), self.assertRaises(TagProfilesConfigError):
                self._apply(value)


if __name__ == "__main__":
    unittest.main()
