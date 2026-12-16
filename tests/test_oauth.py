"""Day009·010·012·013: OAuth 2.1 + PKCE 인가 서버, OIDC id_token, 소속·직책 클레임, step-up 상한"""
import jwt
import pytest

from app.security import aserver, authlog
from app.security.oidc import OIDCError, validate_id_token
from app.security.tokens import TokenError, verify
from tests.conftest import REDIRECT, pkce_flow


def test_full_flow_issues_access_and_id_token(as_client):
    _, r, t = pkce_flow(as_client, "lee.sub", "openid kb:read", nonce="n-42")
    assert r.status_code == 302 and t.status_code == 200
    body = t.json()
    user = verify(body["access_token"], {"kb:read"})
    # 소속·직책이 토큰 클레임으로 들어온다 — 리소스 서버는 이 값과 회의 참석자 메타데이터로 공개 범위를 판단한다
    assert (user.name, user.org, user.role, user.is_prime) == ("이오리", "다온골조", "현장대리인", False)
    claims = validate_id_token(body["id_token"], as_client.get("/jwks.json").json(), aserver.ISSUER,
                               aserver.CLIENT_ID, "n-42")
    assert claims["sub"] == "lee.sub" and claims["org"] == "다온골조"


def test_id_token_nonce_and_audience(as_client):
    _, _, t = pkce_flow(as_client, nonce="real")
    jwks = as_client.get("/jwks.json").json()
    with pytest.raises(OIDCError, match="nonce"):
        validate_id_token(t.json()["id_token"], jwks, aserver.ISSUER, aserver.CLIENT_ID, "attacker")
    with pytest.raises(OIDCError, match="aud"):  # access_token 을 id_token 자리에 넣으면 aud 가 다르다
        validate_id_token(t.json()["access_token"], jwks, aserver.ISSUER, aserver.CLIENT_ID, "real")


def test_no_openid_no_id_token(as_client):
    _, _, t = pkce_flow(as_client, scope="kb:read")
    assert "id_token" not in t.json()


def test_metadata(as_client):
    m = as_client.get("/.well-known/openid-configuration").json()
    assert m["code_challenge_methods_supported"] == ["S256"] and m["grant_types_supported"] == ["authorization_code"]


def test_wrong_verifier_and_code_reuse(as_client):
    from urllib.parse import parse_qs, urlparse

    from app.security.pkce import make_challenge, make_verifier
    v = make_verifier()
    r = as_client.post("/authorize", follow_redirects=False, data={
        "response_type": "code", "client_id": aserver.CLIENT_ID, "redirect_uri": REDIRECT, "state": "s",
        "code_challenge": make_challenge(v), "scope": "kb:read", "username": "park.client", "password": "demo1234"})
    code = parse_qs(urlparse(r.headers["location"]).query)["code"][0]
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "client_id": aserver.CLIENT_ID}
    bad = as_client.post("/token", data={**form, "code_verifier": make_verifier()})
    assert bad.json()["detail"]["error"] == "invalid_grant"  # 가로챈 코드 + 다른 verifier
    again = as_client.post("/token", data={**form, "code_verifier": v})
    assert again.json()["detail"]["error"] == "invalid_grant"  # 실패한 시도로도 코드는 이미 소모됐다


def test_authorize_rejections(as_client):
    _, r, _ = pkce_flow(as_client, redirect_uri="http://evil.example/cb")
    assert r.status_code == 400 and "location" not in r.headers
    _, r, _ = pkce_flow(as_client, username="kim.pm", scope="kb:read audit:read")
    assert r.json()["detail"]["error"] == "invalid_scope"  # 원청이라도 현장소장이 아니면 audit:read 는 상한 밖
    _, r, _ = pkce_flow(as_client, resource="https://other-api.example")
    assert r.json()["detail"]["error"] == "invalid_target"
    _, r, _ = pkce_flow(as_client, password="wrong")
    assert r.status_code == 401


def test_stepup_scope_is_issued_only_to_site_head(as_client):
    _, _, t = pkce_flow(as_client, "hong.site", "openid kb:read audit:read")
    assert "audit:read" in t.json()["scope"]
    with pytest.raises(TokenError) as e:
        verify(pkce_flow(as_client, "hong.site", "openid kb:read")[2].json()["access_token"], {"audit:read"})
    assert e.value.status == 403 and "audit:read" in e.value.scope
    _, r, _ = pkce_flow(as_client, "park.client", "openid kb:read audit:read")
    assert r.json()["detail"]["error"] == "invalid_scope"  # 발주처 감독관도 현장 열람 감사는 받을 수 없다


# ---------------------------------------------------------------- 로그인 보호 (Day010 제한 · Day016 step-up)
@pytest.fixture()
def fresh_fails():
    aserver.FAILS.clear()
    yield
    aserver.FAILS.clear()


def test_lockout_after_repeated_failures(as_client, fresh_fails):
    n = aserver.settings.login_max_fails
    for _ in range(n - 1):
        _, r, _ = pkce_flow(as_client, username='kim.pm', password='wrong')
        assert r.status_code == 401
    _, r, _ = pkce_flow(as_client, username='kim.pm', password='wrong')
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0       # n 번째 실패에서 잠긴다
    _, r, _ = pkce_flow(as_client, username='kim.pm')                                                     # 잠긴 동안은 맞는 비밀번호도 거부
    assert r.status_code == 429
    aserver.FAILS['kim.pm']["until"] = 0                                 # 잠금 시간이 지나면
    _, r, _ = pkce_flow(as_client, username='kim.pm')
    assert r.status_code == 302


def test_success_resets_failure_count(as_client, fresh_fails):
    for _ in range(aserver.settings.login_max_fails - 1):
        pkce_flow(as_client, username='lee.sub', password='wrong')
    _, r, _ = pkce_flow(as_client, username='lee.sub')
    assert r.status_code == 302 and 'lee.sub' not in aserver.FAILS
    _, r, _ = pkce_flow(as_client, username='lee.sub', password='wrong')
    assert r.status_code == 401                                              # 다시 1회부터 센다


def test_password_hash_salted_per_account():
    (s1, h1), (s2, h2) = aserver.CREDENTIALS['kim.pm'], aserver.CREDENTIALS['lee.sub']
    assert s1 != s2 and h1 != h2                                             # 같은 비밀번호라도 해시가 다르다
    assert aserver.authenticate('kim.pm', aserver.settings.demo_password)["name"]
    assert aserver.authenticate("nobody", aserver.settings.demo_password) is None
    assert all("pw" not in u for u in aserver.USERS.values())                # 계정 원장에 해시를 두지 않는다


def test_empty_scope_gets_role_default_login_scope(as_client, fresh_fails):
    """scope 를 비우면 역할별 기본 로그인 scope — 권한 상승 scope 는 들어가지 않는다."""
    _, r, t = pkce_flow(as_client, username='hong.site', scope='')
    assert t.status_code == 200 and set(t.json()["scope"].split()) == set(['kb:read', 'openid']) and t.json()["expires_in"] == aserver.TOKEN_TTL


def test_step_up_token_is_short_lived_and_audited(as_client, fresh_fails):
    _, r, t = pkce_flow(as_client, username='hong.site', scope='openid kb:read audit:read')
    assert t.status_code == 200 and t.json()["expires_in"] == aserver.STEPUP_TTL
    c = jwt.decode(t.json()["access_token"], options={"verify_signature": False})
    assert c["exp"] - c["iat"] == aserver.STEPUP_TTL and 'audit:read' in c["scope"].split()
    pkce_flow(as_client, username='lee.sub', password='wrong')
    events = [(a["event"], a["user"]) for a in authlog.recent(20)]
    assert ("step_up", 'hong.site') in events and ("login_failed", 'lee.sub') in events
    assert all("password" not in a and "pw" not in a for a in authlog.recent(20))
