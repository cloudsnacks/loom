"""A Cognito user pool as the OIDC provider: which of its tokens sign somebody in, and as whom."""

import json
import time
import unittest
from unittest.mock import MagicMock, patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from app.dependencies.auth import authenticate_bearer_token, get_current_user_token, get_token_claims
from app.services.jwt_validator import is_cognito_issuer

POOL = "https://cognito-idp.eu-west-1.amazonaws.com/eu-west-1_Pool"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
IDP = {
    "id": 1, "provider_type": "generic_oidc", "issuer_url": POOL, "client_id": "kattle", "audience": None,
    "jwks_uri": f"{POOL}/.well-known/jwks.json", "group_claim_path": "cognito:groups",
    "group_mappings": {"admins": ["t-admin", "g-admins-super"]},
}
ACCESS = {"iss": POOL, "sub": "1-2-3", "token_use": "access", "client_id": "kattle", "username": "ana", "cognito:groups": ["admins"]}


def _token(key: rsa.RSAPrivateKey = KEY, **changes: object) -> str:
    claims = {k: v for k, v in {**ACCESS, "exp": time.time() + 300, **changes}.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k"})


def _connection(token: str) -> MagicMock:
    return MagicMock(headers={"Authorization": f"Bearer {token}"})


class TestCognitoTokens(unittest.TestCase):
    def setUp(self) -> None:
        published = {**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())), "kid": "k"}
        self.idp = dict(IDP)
        for started in (
            patch.dict("os.environ", {"LOOM_COGNITO_USER_POOL_ID": ""}),
            patch("app.services.jwt_validator._get_jwks", return_value={"keys": [published]}),
            patch("app.dependencies.auth._get_active_idp_cached", side_effect=lambda: self.idp),
        ):
            started.start()
            self.addCleanup(started.stop)
        userinfo = patch("app.dependencies.auth.read_userinfo", return_value={})
        self.userinfo = userinfo.start()
        self.addCleanup(userinfo.stop)

    def _refused(self, token: str) -> None:
        with self.assertRaises(HTTPException) as raised:
            authenticate_bearer_token(token, _connection(token))
        self.assertEqual(raised.exception.status_code, 401)
        self.assertIsNone(get_current_user_token(_connection(token)))
        self.assertIsNone(get_token_claims(_connection(token)))

    def test_an_access_token_of_the_configured_client_signs_in(self) -> None:
        token = _token()
        user = authenticate_bearer_token(token, _connection(token))
        self.assertEqual((user.sub, user.username, user.groups), ("1-2-3", "ana", ["t-admin", "g-admins-super"]))
        self.userinfo.assert_not_called()
        self.assertEqual(get_current_user_token(_connection(token)), token)
        self.assertEqual(get_token_claims(_connection(token))["sub"], "1-2-3")

    def test_what_is_refused(self) -> None:
        for name, token in {
            "another client's": _token(client_id="other"),
            "no client": _token(client_id=None),
            "an id token": _token(token_use="id", aud="kattle", client_id=None),
            "an id token that names the client as well": _token(token_use="id", aud="kattle"),
            "no token_use": _token(token_use=None),
            "another pool's": _token(iss=POOL.replace("Pool", "Other")),
            "another pool's key": _token(OTHER_KEY),
            "for a resource, by the same client": _token(aud="https://api.example.com"),
            "for a resource among others": _token(aud=["https://api.example.com"]),
            "an empty aud": _token(aud=[]),
            "expired": _token(exp=time.time() - 60),
        }.items():
            with self.subTest(name):
                self._refused(token)

    def test_a_configured_audience_is_the_resource(self) -> None:
        self.idp["audience"] = "https://loom.example.com"
        token = _token(aud="https://loom.example.com")
        self.assertEqual(authenticate_bearer_token(token, _connection(token)).username, "ana")
        self._refused(_token())
        self._refused(_token(aud="kattle"))

    def test_another_provider_still_needs_an_aud(self) -> None:
        self.idp["issuer_url"] = "https://id.example.com"
        self._refused(_token(iss="https://id.example.com"))
        token = _token(iss="https://id.example.com", aud="kattle", token_use=None, email="ana@example.com")
        self.assertEqual(authenticate_bearer_token(token, _connection(token)).username, "ana@example.com")

    def test_only_a_user_pool_is_cognito(self) -> None:
        for issuer in (POOL, POOL.replace("cognito-idp", "issuer-cognito-idp")):
            self.assertTrue(is_cognito_issuer(issuer))
        for issuer in (
            "https://cognito-idp.eu-west-1.amazonaws.com.example.com/p", "https://example.com/cognito-idp.eu-west-1.amazonaws.com/p",
            "http://cognito-idp.eu-west-1.amazonaws.com/p", "https://cognito-idp.eu-west-1.amazonaws.com/", POOL + "\n", POOL + "/x",
        ):
            self.assertFalse(is_cognito_issuer(issuer), issuer)


if __name__ == "__main__":
    unittest.main()
