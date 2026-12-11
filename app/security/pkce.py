"""PKCE(RFC 7636): 인가 코드를 가로채도 원래 클라이언트만 토큰으로 바꿀 수 있게 하는 장치. (Day009)"""
import base64
import hashlib
import secrets


def make_verifier() -> str:
    """code_verifier: 43~128자의 무작위 문자열(클라이언트만 알고 있는 비밀)."""
    return secrets.token_urlsafe(48)[:64]


def make_challenge(verifier: str) -> str:
    """code_challenge = BASE64URL(SHA256(verifier)), 끝의 '=' 패딩은 제거."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def verify(verifier: str, challenge: str) -> bool:
    return secrets.compare_digest(make_challenge(verifier), challenge)
