"""LTI 1.3 范围与校验契约测试（6.1–6.2）。"""
from __future__ import annotations

import time

import pytest

jwt = pytest.importorskip("jwt")
crypto = pytest.importorskip("cryptography")

from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402

from edu_assembly.lti.scope import deep_link_items, scope_course  # noqa: E402
from edu_assembly.lti.verify import (  # noqa: E402
    CLAIM_DEPLOYMENT, NonceStore, LaunchError, verify_jwt)

COURSE = {
    "course_id": "course-x", "title": "Calculus",
    "outline": [
        {"section_id": "s1", "title": "Limits", "items": []},
        {"section_id": "s2", "title": "Derivatives", "items": []},
    ],
}
CLIENT_ID = "tool-client"
ISSUER = "https://lms.example"
DEPLOYMENT = "deploy-1"


def _keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = key.public_key().public_numbers()
    jwk = {"kty": "RSA", "kid": "k1",
           "n": jwt.utils.to_base64url_uint(pub.n).decode(),
           "e": jwt.utils.to_base64url_uint(pub.e).decode()}
    return key, {"keys": [jwk]}


def _claims(**over):
    now = int(time.time())
    base = {"iss": ISSUER, "aud": CLIENT_ID, "exp": now + 300,
            "nonce": "n-1", CLAIM_DEPLOYMENT: DEPLOYMENT}
    base.update(over)
    return base


def _token(key, **over):
    return jwt.encode(_claims(**over), key, algorithm="RS256", headers={"kid": "k1"})


def test_scope_selection_returns_only_chosen_section():
    scoped = scope_course(COURSE, "s2")
    assert [s["section_id"] for s in scoped["outline"]] == ["s2"]
    assert len(scope_course(COURSE, None)["outline"]) == 2
    with pytest.raises(ValueError):
        scope_course(COURSE, "nope")


def test_deep_link_items_carry_section():
    assert deep_link_items(COURSE, "s1")[0]["custom"] == {"section_id": "s1"}
    assert deep_link_items(COURSE)[0]["custom"] == {}


def test_valid_launch_passes():
    key, jwks = _keypair()
    claims = verify_jwt(_token(key), jwks, CLIENT_ID, ISSUER, DEPLOYMENT)
    assert claims["nonce"] == "n-1"


def test_tampered_signature_rejected():
    _, jwks = _keypair()
    other, _ = _keypair()
    with pytest.raises(LaunchError) as e:
        verify_jwt(_token(other), jwks, CLIENT_ID, ISSUER, DEPLOYMENT)
    assert e.value.reason == "bad_signature"


def test_wrong_deployment_rejected():
    key, jwks = _keypair()
    with pytest.raises(LaunchError) as e:
        verify_jwt(_token(key, **{CLAIM_DEPLOYMENT: "other"}), jwks, CLIENT_ID, ISSUER, DEPLOYMENT)
    assert e.value.reason == "bad_deployment"


def test_expired_token_rejected():
    key, jwks = _keypair()
    with pytest.raises(LaunchError) as e:
        verify_jwt(_token(key, exp=int(time.time()) - 60), jwks, CLIENT_ID, ISSUER, DEPLOYMENT)
    assert e.value.reason == "expired"


def test_missing_nonce_rejected():
    key, jwks = _keypair()
    payload = _claims()
    payload.pop("nonce")
    token = jwt.encode(payload, key, algorithm="RS256", headers={"kid": "k1"})
    with pytest.raises(LaunchError) as e:
        verify_jwt(token, jwks, CLIENT_ID, ISSUER, DEPLOYMENT)
    assert e.value.reason.startswith("missing_")


def test_nonce_replay_rejected():
    store = NonceStore()
    store.claim("n-1")
    with pytest.raises(LaunchError) as e:
        store.claim("n-1")
    assert e.value.reason == "replayed_nonce"
