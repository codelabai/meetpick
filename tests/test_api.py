"""Day007·008·010·011·016·022: API, 인증 실패 6종, PRM, step-up, 참석 관계별 회의·결정 대장, 청킹 미리보기, SSE·WebSocket, 토큰 버킷"""
import time

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.config import settings
from app.security.aserver import ISSUER, KID, PRIVATE_KEY, RESOURCE
from tests.conftest import mint

Q = {"question": "3층 슬래브 타설 언제야?"}


def forge(**over):
    now = int(time.time())
    claims = {"sub": "lee.sub", "name": "이오리", "org": "다온골조", "role": "현장대리인", "scope": "kb:read",
              "iss": ISSUER, "aud": RESOURCE, "iat": now, "exp": now + 600, **over}
    return jwt.encode(claims, PRIVATE_KEY, algorithm="RS256", headers={"kid": KID})


def test_auth_failures_six(client):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    bad_sig = jwt.encode({"sub": "lee.sub", "org": "한결건설", "scope": "kb:read", "aud": RESOURCE, "iss": ISSUER,
                          "exp": time.time() + 60}, other, algorithm="RS256", headers={"kid": KID})
    cases = [None, "abc", bad_sig, forge(exp=int(time.time()) - 5), forge(aud="https://other-api.example"),
             forge(iss="https://evil.example")]
    for tok in cases:  # 없음 · 형식 오류 · 서명 위조(소속을 원청으로 바꿔도) · 만료 · aud 불일치 · iss 불일치
        h = {"Authorization": f"Bearer {tok}"} if tok else {}
        assert client.post("/chat", json=Q, headers=h).status_code == 401


def test_prm_discovery_chain(client):
    r = client.get("/me")
    assert r.status_code == 401 and "resource_metadata=" in r.headers["www-authenticate"]
    prm = client.get("/.well-known/oauth-protected-resource").json()
    assert prm["resource"] == RESOURCE and prm["authorization_servers"] == [settings.as_url]


def test_stepup_audit(client, auth):
    r = client.get("/audit", headers=auth("hong.site"))   # 로그인 기본 scope 에는 audit:read 가 없다
    assert r.status_code == 403
    assert 'error="insufficient_scope"' in r.headers["www-authenticate"] and "audit:read" in r.json()["detail"]["scope"]
    client.post("/chat", json=Q, headers=auth("lee.sub"))
    ok = client.get("/audit", headers=auth("hong.site", "openid kb:read audit:read")).json()
    reach = {x["user"]: x["meetings"] for x in ok["reach"]}
    assert reach["hong.site"] > reach["lee.sub"] > reach["park.client"] and any(a["user"] == "lee.sub" for a in ok["activity"])
    assert isinstance(ok["auth"], list)   # 인가 서버가 남긴 로그인·권한 상승 기록도 함께 본다


def test_meetings_timeline_hides_unattended(client, auth):
    lee = client.get("/meetings", headers=auth("lee.sub")).json()["meetings"]
    park = client.get("/meetings", headers=auth("park.client")).json()["meetings"]
    assert "M04" not in {m["doc_id"] for m in lee} and [m["doc_id"] for m in park] == ["M03", "M10", "M11", "E02"]
    m10 = next(m for m in client.get("/meetings", headers=auth("kim.pm")).json()["meetings"] if m["doc_id"] == "M10")
    assert m10["decisions"] == 2 and m10["holds"] == 1 and m10["format"] == "VTT"


def test_decision_register(client, auth):
    subs = {s["subject"]: s for s in client.get("/decisions", headers=auth("kim.pm")).json()["subjects"]}
    assert subs["SLAB3"]["changes"] == 2 and subs["SLAB3"]["current"]["doc_id"] == "M07"
    assert "INCREASE" not in subs   # 증액 협상은 현장소장 이상
    assert "INCREASE" in {s["subject"] for s in client.get("/decisions", headers=auth("hong.site")).json()["subjects"]}


def test_actions_and_documents(client, auth):
    a = client.get("/actions", headers=auth("lee.sub")).json()
    assert {r["no"] for r in a["mine"]} == {"A01", "A05", "A11"}
    docs = client.get("/documents", headers=auth("park.client")).json()
    assert docs["visible"] == 7 and all(d["doc_id"] != "M01" for d in docs["documents"])
    m02 = next(d for d in client.get("/documents", headers=auth("kim.pm")).json()["documents"] if d["doc_id"] == "M02")
    assert m02["meta_source"].startswith("VTT NOTE") and m02["masked"] == {"휴대전화(음성)": 1}


def test_chunking_preview(client, auth):
    r = client.get("/chunking/M10", headers=auth("park.client")).json()
    assert set(r["strategies"]) == {"agenda", "turn", "fixed", "recursive", "semantic", "parent_child"}
    agenda = r["strategies"]["agenda"]
    assert agenda[0]["header"].startswith("[2027-04-06") and not any("증액" in c["text"] for c in agenda)
    assert len(r["strategies"]["turn"]) > len(agenda)
    assert client.get("/chunking/M04", headers=auth("park.client")).status_code == 404


def test_me_hides_total_scale(client, auth):
    me = client.get("/me", headers=auth("park.client")).json()
    assert me["visible_meetings"] == 4 and not any(k.startswith("total") for k in me)


def test_filter_preview(client, auth):
    f = client.post("/filter", json={"question": "지난주 안전점검회의에서 정한 것"}, headers=auth()).json()
    assert f["date_from"] == "2027-04-12" and f["meeting_types"] == ["안전점검회의"]


def test_validation_error(client, auth):
    assert client.post("/chat", json={"question": "x"}, headers=auth()).status_code == 422


def test_sse_order(client, auth):
    r = client.post("/chat/stream", json=Q, headers=auth())
    events = [l.split(": ", 1)[1] for l in r.text.splitlines() if l.startswith("event:")]
    assert events[0] == "meta" and events[-1] == "done" and events.count("token") > 5


def test_websocket_chat(client, auth):
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"token": mint("lee.sub"), "question": "내 할 일 뭐 있어?"})
        events = []
        while not events or events[-1] != "done":
            events.append(ws.receive_json()["event"])
        assert events[0] == "meta" and "token" in events


def test_websocket_rejects_bad_token(client):
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"token": "nope", "question": "안녕하세요"})
        assert ws.receive_json()["data"]["error"] == "invalid_token"


def test_token_bucket_429(client, auth):
    h = auth("lee.sub")
    codes = [client.post("/search", json=Q, headers=h).status_code for _ in range(settings.bucket_capacity + 1)]
    assert codes[0] == 200 and codes[-1] == 429


def test_glossary_and_history(client, auth):
    terms = {t["term"] for t in client.get("/glossary", headers=auth()).json()["terms"]}
    assert {"타설", "양생", "기성", "VE"} <= terms
    h = auth("hong.site")
    client.delete("/history", headers=h)
    client.post("/chat", json=Q, headers=h)
    assert len(client.get("/history", headers=h).json()["turns"]) == 1
