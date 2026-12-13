"""Tag profiles from configuration.

Creating an agent needs the tags ``loom:group``, ``loom:application`` and ``loom:owner``, which
the forms take from a tag profile. Loom seeds ``demo-user-1`` to ``demo-user-9`` for its demo.
An installation names its own profiles in ``LOOM_TAG_PROFILES``, a JSON object of profile name
to tags; then the demo profiles are not seeded, and any left from an earlier start are removed.

Configuration is the source of truth for the profiles it names: a change made to one in the
settings UI lasts until the next start. Profiles created in the UI are left alone.
"""

from __future__ import annotations

import json
import os

from sqlalchemy.orm import Session

from app.models.tag_policy import TagPolicy
from app.models.tag_profile import TagProfile

PROFILES_ENV = "LOOM_TAG_PROFILES"
DEMO_PROFILE_NAMES = [f"demo-user-{i}" for i in range(1, 10)]


class TagProfilesConfigError(ValueError):
    """The tag profiles in the environment cannot be used."""


def _configured() -> dict[str, dict[str, str]] | None:
    raw = os.getenv(PROFILES_ENV, "").strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError as e:
        raise TagProfilesConfigError(f"{PROFILES_ENV} is not valid JSON: {e}") from e
    if not isinstance(parsed, dict) or not all(
        isinstance(tags, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in tags.items())
        for tags in parsed.values()
    ):
        raise TagProfilesConfigError(f"{PROFILES_ENV} must be a JSON object of profile name to an object of tags")
    return parsed


def apply_configured_tag_profiles(db: Session) -> bool:
    """Write the configured profiles and remove the demo ones.

    Returns False when none are configured, so the caller seeds the demo profiles. Raises
    ``TagProfilesConfigError`` when a profile lacks a value for a required tag.
    """
    profiles = _configured()
    if profiles is None:
        return False

    required = [p.key for p in db.query(TagPolicy).filter(TagPolicy.required == True).all()]  # noqa: E712
    for name, tags in profiles.items():
        missing = [key for key in required if not tags.get(key, "").strip()]
        if missing:
            raise TagProfilesConfigError(f"{PROFILES_ENV}: profile {name!r} has no value for {', '.join(missing)}")

    db.query(TagProfile).filter(
        TagProfile.name.in_(DEMO_PROFILE_NAMES), TagProfile.name.notin_(list(profiles))
    ).delete(synchronize_session="fetch")
    for name, tags in profiles.items():
        profile = db.query(TagProfile).filter(TagProfile.name == name).first()
        if profile is None:
            profile = TagProfile(name=name)
            db.add(profile)
        profile.set_tags(tags)
    db.commit()
    return True
