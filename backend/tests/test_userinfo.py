"""Groups and the user name read from userinfo when the access token lacks them."""
import json
import time
import unittest
from unittest.mock import MagicMock, patch

from app.dependencies.auth import _build_user_from_external_claims
from app.services import userinfo

ISSUER = "https://idm.example/oauth2/openid/kattle"
USERINFO = "https://idm.example/oauth2/openid/kattle/userinfo"


def _response(body: dict) -> MagicMock:
    resp = MagicMock()
    resp.content = json.dumps(body).encode()
    resp.raise_for_status = MagicMock()
    return resp


def _idp() -> dict:
    return {
        "id": 1,
        "provider_type": "generic_oidc",
        "issuer_url": ISSUER,
        "client_id": "kattle",
        "group_claim_path": "groups",
        "group_mappings": {"kattle-admins@idm.example": ["t-admin", "g-admins-super"]},
    }


class TestUserinfoGroups(unittest.TestCase):
    def setUp(self) -> None:
        userinfo._endpoints.clear()
        userinfo._answers.clear()

    def _fake_get(self, userinfo: dict):
        calls: list[str] = []

        def get(url: str, **kwargs):
            calls.append(url)
            if url.endswith("/.well-known/openid-configuration"):
                return _response({"userinfo_endpoint": USERINFO})
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer tok")
            return _response(userinfo)

        return get, calls

    def test_groups_come_from_userinfo_when_the_token_lacks_them(self) -> None:
        get, _ = self._fake_get({"sub": "u1", "groups": ["kattle-admins@idm.example"]})
        with patch.object(userinfo, "safe_get", side_effect=get):
            user = _build_user_from_external_claims({"sub": "u1", "exp": time.time() + 300}, _idp(), "tok")
        self.assertEqual(user.groups, ["t-admin", "g-admins-super"])
        self.assertIn("agent:read", user.scopes)

    def test_a_token_with_the_claim_and_a_name_never_calls_userinfo(self) -> None:
        with patch.object(userinfo, "safe_get") as get:
            user = _build_user_from_external_claims(
                {"sub": "u1", "preferred_username": "sam", "groups": ["kattle-admins@idm.example"]}, _idp(), "tok"
            )
        get.assert_not_called()
        self.assertEqual(user.groups, ["t-admin", "g-admins-super"])

    def test_groups_in_the_token_win_over_userinfo(self) -> None:
        get, _ = self._fake_get({"sub": "u1", "preferred_username": "sam", "groups": ["other"]})
        with patch.object(userinfo, "safe_get", side_effect=get):
            user = _build_user_from_external_claims(
                {"sub": "u1", "groups": ["kattle-admins@idm.example"], "exp": time.time() + 300}, _idp(), "tok"
            )
        self.assertEqual(user.groups, ["t-admin", "g-admins-super"])
        self.assertEqual(user.username, "sam")

    def test_an_answer_for_another_subject_grants_nothing(self) -> None:
        get, _ = self._fake_get({"sub": "someone-else", "groups": ["kattle-admins@idm.example"]})
        with patch.object(userinfo, "safe_get", side_effect=get):
            user = _build_user_from_external_claims({"sub": "u1", "exp": time.time() + 300}, _idp(), "tok")
        self.assertEqual(user.groups, [])

    def test_a_failing_provider_grants_nothing(self) -> None:
        with patch.object(userinfo, "safe_get", side_effect=OSError("down")):
            user = _build_user_from_external_claims({"sub": "u1", "exp": time.time() + 300}, _idp(), "tok")
        self.assertEqual(user.groups, [])
        self.assertEqual(user.scopes, set())

    def test_groups_are_kept_until_the_token_expires(self) -> None:
        get, calls = self._fake_get({"sub": "u1", "groups": ["kattle-admins@idm.example"]})
        claims = {"sub": "u1", "exp": time.time() + 300}
        with patch.object(userinfo, "safe_get", side_effect=get):
            _build_user_from_external_claims(claims, _idp(), "tok")
            _build_user_from_external_claims(claims, _idp(), "tok")
        self.assertEqual(calls.count(USERINFO), 1)

    def test_a_plain_http_userinfo_endpoint_is_refused(self) -> None:
        def get(url: str, **kwargs):
            return _response({"userinfo_endpoint": "http://idm.example/userinfo"})

        with patch.object(userinfo, "safe_get", side_effect=get):
            user = _build_user_from_external_claims({"sub": "u1", "exp": time.time() + 300}, _idp(), "tok")
        self.assertEqual(user.groups, [])

    def test_the_user_name_comes_from_userinfo_when_the_token_lacks_it(self) -> None:
        get, _ = self._fake_get(
            {"sub": "u1", "preferred_username": "sam", "groups": ["kattle-admins@idm.example"]}
        )
        with patch.object(userinfo, "safe_get", side_effect=get):
            user = _build_user_from_external_claims({"sub": "u1", "exp": time.time() + 300}, _idp(), "tok")
        self.assertEqual(user.username, "sam")

    def test_the_user_name_falls_back_to_email_then_name_then_sub(self) -> None:
        claims = {"sub": "u1", "exp": time.time() + 300}
        for answer, expected in (
            ({"sub": "u1", "email": "sam@idm.example", "name": "Sam"}, "sam@idm.example"),
            ({"sub": "u1", "name": "Sam"}, "Sam"),
            ({"sub": "u1"}, "u1"),
        ):
            userinfo._answers.clear()
            get, _ = self._fake_get(answer)
            with patch.object(userinfo, "safe_get", side_effect=get):
                self.assertEqual(_build_user_from_external_claims(claims, _idp(), "tok").username, expected)

    def test_a_name_in_the_token_wins_over_userinfo(self) -> None:
        get, _ = self._fake_get({"sub": "u1", "preferred_username": "other"})
        with patch.object(userinfo, "safe_get", side_effect=get):
            user = _build_user_from_external_claims(
                {"sub": "u1", "preferred_username": "sam", "exp": time.time() + 300}, _idp(), "tok"
            )
        self.assertEqual(user.username, "sam")

    def test_a_name_from_another_subject_is_not_used(self) -> None:
        get, _ = self._fake_get({"sub": "someone-else", "preferred_username": "mallory"})
        with patch.object(userinfo, "safe_get", side_effect=get):
            user = _build_user_from_external_claims({"sub": "u1", "exp": time.time() + 300}, _idp(), "tok")
        self.assertEqual(user.username, "u1")


if __name__ == "__main__":
    unittest.main()
