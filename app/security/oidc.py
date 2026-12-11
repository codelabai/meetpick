"""OIDC id_token 검증. (Day010 OIDC 통합)

access_token 은 'API 를 쓸 권한', id_token 은 '누가 로그인했는가'다. 화면(클라이언트)은 id_token 을 검증해
로그인 사용자를 확정한다. 검증 순서: kid 로 공개키 → 서명(RS256 만) → iss → aud(=클라이언트) → exp → nonce.
nonce 는 로그인 요청 때 화면이 만든 값이라, 남의 id_token 을 재전송하는 공격을 막는다.
"""
from __future__ import annotations

import jwt
from jwt import PyJWK


class OIDCError(Exception):
    pass


def validate_id_token(token: str, jwks: dict, issuer: str, client_id: str, nonce: str, leeway: int = 30) -> dict:
    try:
        kid = jwt.get_unverified_header(token)["kid"]
        key = next((PyJWK.from_dict(k).key for k in jwks["keys"] if k["kid"] == kid), None)
        if key is None:
            raise OIDCError(f"알 수 없는 kid: {kid}")
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=client_id, issuer=issuer, leeway=leeway)
    except jwt.ExpiredSignatureError:
        raise OIDCError("만료된 id_token") from None
    except jwt.InvalidAudienceError:
        raise OIDCError("aud 불일치: 다른 앱용 id_token") from None
    except jwt.InvalidIssuerError:
        raise OIDCError("iss 불일치: 신뢰하지 않는 발급자") from None
    except jwt.PyJWTError as e:
        raise OIDCError(f"id_token 검증 실패: {e}") from None
    if claims.get("nonce") != nonce:
        raise OIDCError("nonce 불일치: 재전송 공격 의심")
    return claims
