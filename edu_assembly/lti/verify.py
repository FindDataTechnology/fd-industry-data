"""LTI 1.3 message 校验（RS256 JWT + deployment/aud/iss/exp/nonce）。

只做工具侧必需的校验；平台 JWKS 由调用方注入（测试用本地生成的 key）。
"""
from __future__ import annotations

import time

import jwt

CLAIM_DEPLOYMENT = "https://purl.imsglobal.org/spec/lti/claim/deployment_id"
CLAIM_MESSAGE_TYPE = "https://purl.imsglobal.org/spec/lti/claim/message_type"


class LaunchError(Exception):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _key_for(kid: str | None, jwks: dict):
    keys = jwks.get("keys") or []
    for key in keys:
        if kid is None or key.get("kid") == kid:
            return jwt.algorithms.RSAAlgorithm.from_jwk(key)
    raise LaunchError("unknown_key")


def verify_jwt(token: str, jwks: dict, client_id: str, issuer: str,
               deployment_id: str, now: int | None = None) -> dict:
    try:
        header = jwt.get_unverified_header(token)
        key = _key_for(header.get("kid"), jwks)
        claims = jwt.decode(
            token, key, algorithms=["RS256"], audience=client_id, issuer=issuer,
            options={"require": ["exp", "aud", "iss", "nonce"]},
            leeway=5,
        )
    except LaunchError:
        raise
    except jwt.ExpiredSignatureError as e:
        raise LaunchError("expired") from e
    except jwt.InvalidAudienceError as e:
        raise LaunchError("bad_audience") from e
    except jwt.InvalidIssuerError as e:
        raise LaunchError("bad_issuer") from e
    except jwt.InvalidSignatureError as e:
        raise LaunchError("bad_signature") from e
    except jwt.MissingRequiredClaimError as e:
        raise LaunchError(f"missing_{e.claim}") from e
    except jwt.PyJWTError as e:
        raise LaunchError("invalid_token") from e

    if now is not None and claims["exp"] < now:
        raise LaunchError("expired")
    if claims.get(CLAIM_DEPLOYMENT) != deployment_id:
        raise LaunchError("bad_deployment")
    return claims


class NonceStore:
    """进程内 nonce 防重放；多副本部署时换成共享存储。"""

    def __init__(self):
        self._seen: set[str] = set()

    def claim(self, nonce: str) -> None:
        if nonce in self._seen:
            raise LaunchError("replayed_nonce")
        self._seen.add(nonce)
