"""Day009·010·012·013: OAuth 2.1 + PKCE 인가 서버, OIDC id_token, 소속·직책 클레임, step-up 상한"""
import pytest

from app.security import aserver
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
