"""OAuth 2.1 인가 서버 + OIDC. (Day009 OAuth 2.1 + PKCE, Day010 OIDC, Day012 Resource Indicator)

리소스 서버(app.main)와 분리된 독립 서버다. 토큰은 RS256(비대칭키)으로 서명하므로 리소스 서버는
공개키(JWKS)만으로 검증하고 서명 비밀키를 공유하지 않는다.

실행: uvicorn app.security.aserver:app --port 8031

OAuth 2.1 규칙: 인가 코드 흐름만(implicit·password 없음) · 모든 클라이언트 PKCE S256 필수 ·
redirect_uri 정확히 일치 · 인가 코드 1회용 60초.
OIDC: scope 에 openid 가 있으면 id_token(누가 로그인했는가)을 함께 준다. id_token 의 aud 는 클라이언트,
access_token 의 aud 는 리소스(API)다. 둘을 바꿔 쓰면 검증에서 막힌다.

소속·직책 클레임: 현장 사용자 원장의 소속 회사(org)·직책(role)을 access_token 클레임에 싣는다.
리소스 서버는 이 클레임과 회의 메타데이터(참석자)를 맞대어 회의록 공개 범위를 판단한다(참석 관계 기반 권한).

단순화(데모): 사용자 인증은 브라우저 로그인 페이지 대신 authorize 요청의 계정 정보로 한다.
Streamlit Cloud 는 외부 포트가 하나뿐이라 브라우저가 인가 서버에 닿을 수 없어, 화면 서버가 사용자 에이전트를 겸한다.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from urllib.parse import urlencode

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Form, HTTPException
from fastapi.responses import RedirectResponse

from ..config import settings
from . import pkce

ISSUER = settings.as_url
RESOURCE = settings.resource_uri
CLIENT_ID = "meetpick-ui"
CLIENTS = {CLIENT_ID: {"redirect_uris": {"http://localhost:8501/callback"},
                       "scopes": {"openid", "kb:read", "audit:read"}}}

# scope 상한은 직책으로 정한다. 아무리 넓게 요청해도 상한 밖은 발급되지 않는다.
#   kb:read    현장 사용자 전원 — 회의 기록 검색·답변·결정 대장·내 조치
#   audit:read 원청 현장소장만 — 회의록 열람 감사(누가 무엇을 물었나) (로그인 때는 받지 않고 필요할 때 step-up)
def scope_ceiling(user: dict) -> set[str]:
    prime_head = user["org"] == "한결건설" and user["role"] == "현장소장"
    return {"openid", "kb:read"} | ({"audit:read"} if prime_head else set())


CODE_TTL, TOKEN_TTL, ID_TTL = 60, 3600, 600

PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_KEY = PRIVATE_KEY.public_key()
KID = "meetpick-key-1"

app = FastAPI(title="meetpick Authorization Server")
CODES: dict[str, dict] = {}  # 운영에서는 Redis 에 TTL 로 둔다

_SALT = b"meetpick-demo-salt"


def hash_pw(pw: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), _SALT, 100_000).hex()


# 시연 계정(비밀번호 demo1234). 계정 원장은 인가 서버만 가진다 — 리소스 서버는 토큰만 믿는다.
USERS = {
    "hong.site": {"name": "홍기흥", "org": "한결건설", "role": "현장소장", "pw": hash_pw("demo1234")},
    "kim.pm": {"name": "김모란", "org": "한결건설", "role": "공무팀 대리", "pw": hash_pw("demo1234")},
    "lee.sub": {"name": "이오리", "org": "다온골조", "role": "현장대리인", "pw": hash_pw("demo1234")},
    "park.client": {"name": "박미금", "org": "세움바이오", "role": "시설팀 감독관", "pw": hash_pw("demo1234")},
}
ATTRS = ("name", "org", "role")


def authenticate(username: str, password: str) -> dict | None:
    rec = USERS.get(username)
    if rec and hmac.compare_digest(rec["pw"], hash_pw(password)):
        return {"username": username, **{k: v for k, v in rec.items() if k != "pw"}}
    return None


def oauth_error(error: str, desc: str, status: int = 400):
    raise HTTPException(status, {"error": error, "error_description": desc})


@app.get("/.well-known/oauth-authorization-server")
@app.get("/.well-known/openid-configuration")
def metadata() -> dict:
    """RFC 8414 / OIDC Discovery: 클라이언트가 엔드포인트와 지원 방식을 자동으로 찾는다."""
    return {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize", "token_endpoint": f"{ISSUER}/token",
            "jwks_uri": f"{ISSUER}/jwks.json", "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"], "code_challenge_methods_supported": ["S256"],
            "scopes_supported": sorted(CLIENTS[CLIENT_ID]["scopes"]), "id_token_signing_alg_values_supported": ["RS256"]}


@app.post("/authorize")
def authorize(response_type: str = Form(), client_id: str = Form(), redirect_uri: str = Form(),
              code_challenge: str = Form(), state: str = Form(), username: str = Form(), password: str = Form(),
              code_challenge_method: str = Form("S256"), scope: str = Form("openid kb:read"),
              resource: str = Form(""), nonce: str = Form("")):
    client = CLIENTS.get(client_id)
    if not client:
        oauth_error("invalid_client", "등록되지 않은 클라이언트")
    if redirect_uri not in client["redirect_uris"]:
        oauth_error("invalid_request", "redirect_uri 불일치")  # 절대 리다이렉트하지 않는다 — 코드 유출 차단
    if response_type != "code":
        oauth_error("unsupported_response_type", "OAuth 2.1 은 code 만 지원")
    if code_challenge_method != "S256":
        oauth_error("invalid_request", "PKCE 는 S256 만 허용")
    if resource and resource != RESOURCE:
        oauth_error("invalid_target", f"등록되지 않은 리소스: {resource}")
    user = authenticate(username, password)
    if not user:
        oauth_error("access_denied", "아이디 또는 비밀번호가 올바르지 않습니다", 401)
    allowed = scope_ceiling(user) & client["scopes"]
    requested = set(scope.split())
    if not requested <= allowed:
        oauth_error("invalid_scope", f"역할에 허용되지 않은 scope: {' '.join(sorted(requested - allowed))}")
    code = secrets.token_urlsafe(24)
    CODES[code] = {"client_id": client_id, "redirect_uri": redirect_uri, "challenge": code_challenge, "nonce": nonce,
                   "scope": " ".join(sorted(requested)), "user": user, "exp": time.time() + CODE_TTL}
    return RedirectResponse(f"{redirect_uri}?{urlencode({'code': code, 'state': state})}", status_code=302)


def issue_token(user: dict, client_id: str, scope: str, resource: str = RESOURCE, ttl: int = TOKEN_TTL) -> str:
    now = int(time.time())
    claims = {"iss": ISSUER, "sub": user["username"], **{k: user[k] for k in ATTRS},
              "client_id": client_id, "scope": scope, "aud": resource, "iat": now, "exp": now + ttl,
              "jti": secrets.token_hex(8)}
    return jwt.encode(claims, PRIVATE_KEY, algorithm="RS256", headers={"kid": KID})


def issue_id_token(user: dict, client_id: str, nonce: str) -> str:
    now = int(time.time())
    claims = {"iss": ISSUER, "sub": user["username"], "aud": client_id, "nonce": nonce, "name": user["name"],
              "org": user["org"], "iat": now, "auth_time": now, "exp": now + ID_TTL}
    return jwt.encode(claims, PRIVATE_KEY, algorithm="RS256", headers={"kid": KID})


@app.post("/token")
def token(grant_type: str = Form(), code: str = Form(), redirect_uri: str = Form(), client_id: str = Form(),
          code_verifier: str = Form(), resource: str = Form("")) -> dict:
    if grant_type != "authorization_code":
        oauth_error("unsupported_grant_type", "authorization_code 만 지원")
    if resource and resource != RESOURCE:
        oauth_error("invalid_target", f"등록되지 않은 리소스: {resource}")
    info = CODES.pop(code, None)  # 꺼내는 순간 삭제 — 인가 코드는 1회용이다
    if not info or info["exp"] < time.time():
        oauth_error("invalid_grant", "없거나 만료되었거나 이미 사용된 코드")
    if info["client_id"] != client_id or info["redirect_uri"] != redirect_uri:
        oauth_error("invalid_grant", "client_id 또는 redirect_uri 불일치")
    if not pkce.verify(code_verifier, info["challenge"]):
        oauth_error("invalid_grant", "PKCE 검증 실패 — 코드를 가로채도 verifier 없이는 토큰을 받을 수 없다")
    out = {"access_token": issue_token(info["user"], client_id, info["scope"]), "token_type": "Bearer",
           "expires_in": TOKEN_TTL, "scope": info["scope"]}
    if "openid" in info["scope"].split():
        out["id_token"] = issue_id_token(info["user"], client_id, info["nonce"])
    return out


@app.get("/jwks.json")
def jwks() -> dict:
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(PUBLIC_KEY, as_dict=True) | {"kid": KID, "use": "sig", "alg": "RS256"}
    return {"keys": [jwk]}


def _build_sig() -> str:
    try:
        from ..buildsig import code_hash
        return code_hash()
    except Exception:
        return ""


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "issuer": ISSUER, "build": _build_sig()}


def principal(username: str):
    """사용자 원장 → Principal. 평가·테스트가 '그 사람'을 만들 때 쓴다."""
    from ..domain import Principal
    u = USERS[username]
    return Principal(username, u["name"], u["org"], u["role"])
