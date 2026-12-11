"""리소스 서버 측 토큰 검증. (Day011 PRM, Day012 audience 검증, Day016 scope challenge)

인가 서버(app.security.aserver)가 RS256 으로 서명한 토큰을 공개키(JWKS)로 검증한다.
서명 비밀키는 인가 서버만 가지므로, 이 서버가 탈취돼도 토큰을 위조할 수 없다.

검증 실패는 TokenError 로 구분해 올리고, 엔드포인트가 OAuth 챌린지 응답으로 바꾼다:
- 401 invalid_token: 토큰이 없거나·만료·위조·aud 불일치 (Day013 confused deputy 차단의 핵심)
- 403 insufficient_scope: 토큰은 정상이지만 필요한 scope 가 없음 — 필요 scope 를 힌트로 실어 보낸다
"""
from __future__ import annotations

import time

import httpx
import jwt
from jwt import PyJWK

from ..config import settings
from ..domain import Principal

_jwks_cache: dict = {"fetched_at": 0.0, "keys": {}}
JWKS_TTL = 300


def _fetch_jwks() -> dict:
    """인가 서버의 JWKS 에서 공개키를 가져온다. 캐시하며, 가져올 수 없으면 캐시라도 쓴다."""
    if time.time() - _jwks_cache["fetched_at"] < JWKS_TTL and _jwks_cache["keys"]:
        return _jwks_cache["keys"]
    r = httpx.get(f"{settings.as_url}/jwks.json", timeout=5)
    r.raise_for_status()
    keys = {k["kid"]: PyJWK.from_dict(k) for k in r.json()["keys"]}
    _jwks_cache.update(fetched_at=time.time(), keys=keys)
    return keys


def inject_test_keys(keys: dict) -> None:
    """테스트에서 프로세스 내 인가 서버의 공개키를 직접 심는다(공개키는 공개값이라 민감 정보가 아니다)."""
    _jwks_cache.update(fetched_at=time.time(), keys=keys)


class TokenError(Exception):
    def __init__(self, error: str, desc: str, status: int = 401, scope: str = ""):
        super().__init__(desc)
        self.error, self.desc, self.status, self.scope = error, desc, status, scope


class User(Principal):
    """검증된 토큰의 주체. 사용자(Principal) + 이번 토큰의 scope."""

    def __init__(self, scope: frozenset, **attrs):
        super().__init__(**attrs)
        object.__setattr__(self, "scope", scope)


def verify(token: str, required_scopes: set[str] | None = None) -> User:
    """RS256 서명·iss·aud·만료·scope 를 검증해 사용자를 돌려준다."""
    try:
        keys = _fetch_jwks()
    except (httpx.HTTPError, KeyError):
        raise TokenError("server_error", "인가 서버의 공개키를 가져올 수 없습니다", 503) from None
    try:
        header = jwt.get_unverified_header(token)
        key = keys.get(header.get("kid"), next(iter(keys.values()), None))
        data = jwt.decode(token, key.key, algorithms=["RS256"], audience=settings.resource_uri,
                          issuer=settings.as_url)
    except jwt.ExpiredSignatureError:
        raise TokenError("invalid_token", "토큰이 만료되었습니다") from None
    except jwt.InvalidAudienceError:
        # 이 서버용으로 발급되지 않은 토큰은 절대 받지 않는다 — 토큰 무단 전달(confused deputy) 차단
        raise TokenError("invalid_token", "이 API 용으로 발급된 토큰이 아닙니다(aud 불일치)") from None
    except jwt.InvalidTokenError as e:
        raise TokenError("invalid_token", f"유효하지 않은 토큰입니다: {e}") from None
    scope = frozenset(data.get("scope", "").split())
    missing = (required_scopes or set()) - scope
    if missing:
        need = " ".join(sorted((required_scopes or set()) | scope))
        raise TokenError("insufficient_scope", f"이 작업에는 추가 권한이 필요합니다: {' '.join(sorted(missing))}",
                         403, need)
    return User(scope, username=data["sub"], name=data.get("name", data["sub"]), org=data.get("org", ""),
                role=data.get("role", ""))
