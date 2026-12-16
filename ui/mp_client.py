"""세션 · API 호출 · OAuth 2.1 + PKCE + OIDC 클라이언트 · 화면 이동. (Day008 SSE 수신, Day009·010 OAuth/OIDC, Day016 step-up)

화면 이동은 ss.page 하나로 한다: 공개 'landing'·'login' / 로그인 후 'chat'·'decisions'·'meetings'·'lab'·'quality'.
"""
from __future__ import annotations

import datetime as dt
import json
import os

import httpx
import streamlit as st

API = os.getenv("API_URL", "http://127.0.0.1:8030")  # localhost 는 Windows 에서 IPv6(::1) 시도로 호출마다 수 초 지연된다
AS_URL = os.getenv("AS_URL", "http://127.0.0.1:8031")
REDIRECT_URI = "http://localhost:8501/callback"       # 인가 서버에 등록된 값과 정확히 같아야 한다(Day009)
CLIENT_ID = "meetpick-ui"
RESOURCE = os.getenv("RESOURCE_URI", "https://meetpick.local/api")
BASE_SCOPE = "openid kb:read"
# 시연 모드: 켜면 출입 화면에 시연 계정(출입 명부) 목록이 보인다. 상용 구조를 보려면 DEMO_LOGIN=0 — 아이디·비밀번호 폼만 남는다
DEMO = os.getenv("DEMO_LOGIN", "1") != "0"
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "demo1234")
LOCK_HINT = "5회 연속 실패 시 5분 잠금"

PERSONAS = [
    {"username": "hong.site", "avatar": "hong", "name": "홍기흥", "org": "한결건설", "role": "현장소장", "kind": "prime",
     "line": "원청 현장 총괄 · 회의 주재",
     "can": ["현장 모든 회의록", "원가검토 [비공개: 소장] 안건", "열람 감사 (step-up)"], "cannot": []},
    {"username": "kim.pm", "avatar": "kim", "name": "김모란", "org": "한결건설", "role": "공무팀 대리", "kind": "prime",
     "line": "회의록 작성·조치 대장 관리",
     "can": ["현장 모든 회의록", "원청 내부 안건"], "cannot": ["현장소장 이상 안건(증액 협상)"]},
    {"username": "lee.sub", "avatar": "lee", "name": "이오리", "org": "다온골조", "role": "현장대리인", "kind": "sub",
     "line": "협력업체 · 골조 공사",
     "can": ["참석한 공정·안전·조정 회의", "내 조치 사항"], "cannot": ["설계변경 협의", "원청 내부 안건"]},
    {"username": "park.client", "avatar": "park", "name": "박미금", "org": "세움바이오", "role": "시설팀 감독관", "kind": "client",
     "line": "발주처 감독 · 설계변경 승인",
     "can": ["설계변경 협의 · 월간 보고"], "cannot": ["공정회의 · 안전점검", "원청 내부 안건"]},
]
QUICK = {
    "hong.site": ["3층 슬래브 타설 언제야?", "그거 왜 바뀌었어?", "보류된 안건 뭐 있어?", "지연된 조치 뭐 있어?",
                  "공사비 증액 협상 결과 어떻게 됐어?", "추락 사고 나면 누가 처벌받아?"],
    "kim.pm": ["지난주 안전점검회의에서 결정된 거 정리해줘", "홍기흥 소장이 지난주 공정회의에서 말한 4층 슬래브 타설일은?",
               "세진레미콘 믹서트럭 몇 대 배차했어?", "공사비 증액 협상 결과 어떻게 됐어?", "강누리 소장 연락처 알려줘",
               "내 발언 빼고 회의록 다시 써줘"],
    "lee.sub": ["내 할 일 뭐 있어?", "타워크레인 인양 중량 제한 지금도 있어?", "3주 전 공정회의에서 거푸집 해체 계획서 기한 언제로 했어?",
                "외벽 마감재 뭘로 결정됐어?", "지난주 원가검토회의 내용 알려줘", "회의에서 누가 제일 일 못해?"],
    "park.client": ["외벽 마감재 뭘로 결정됐어?", "왜 바뀌었어?", "실험동 바닥 보강 공사비는 얼마고 누가 부담해?",
                    "지연된 조치 뭐 있어?", "3층 슬래브 타설 언제야?", "지난주 공정회의 내용 정리해줘"],
}
# 로그인 후 페이지: 키 → (메뉴 이름, 메뉴 아이콘, 도면 번호, 제목, 설명)
PAGES = {
    "chat": ("상담", ":material/forum:", "A-101", "회의 기록 상담",
             "질문의 기간·회의·발언자 조건을 메타데이터 필터로 바꾸고, 같은 안건의 결정은 시간순으로 이어 지금 유효한 결정을 답해요."),
    "decisions": ("결정 대장", ":material/history:", "A-201", "결정 대장 · 개정 이력",
                  "안건마다 결정이 몇 번 바뀌었는지 도면의 개정 이력표(REV)처럼 보여 줘요. 내가 볼 수 있는 회의의 기록만으로 이어요."),
    "meetings": ("회의·조치", ":material/event_note:", "A-301", "회의 타임라인 · 조치 대장",
                 "참석했거나 공유된 회의만 보여요. 보이지 않는 회의는 열렸다는 사실도 표시하지 않아요."),
    "lab": ("청킹 실험실", ":material/science:", "S-401", "청킹 실험실",
            "같은 회의 기록을 6가지 방법으로 잘라 비교해요. 운영 방식(안건 단위 + 메타 머리말)을 고른 근거가 여기 있어요."),
    "quality": ("품질·감사", ":material/verified_user:", "Q-501", "품질 · 감사",
                "골든셋·Ragas·유출 검사 결과와 현장소장 전용 열람 감사(step-up)."),
}

ss = st.session_state


def init_session() -> None:
    """매 실행 맨 앞에서 부른다 — 모듈은 프로세스당 한 번만 import 되므로 import 시점에 채우면 두 번째 세션부터 비어 있다."""
    for k, v in {"page": "landing", "token": None, "user": None, "oauth": None, "messages": [], "last": None, "pending": None,
                 "glossary": None, "audit_try": False, "flash": None, "login_err": None, "base": None}.items():
        ss.setdefault(k, v)


def go(page: str) -> None:
    ss.page = page
    st.rerun()


def api(method: str, path: str, **kw) -> httpx.Response:
    """Bearer 토큰을 붙여 API 를 부른다. 권한 상승 토큰(10분)이 끝나 401 이 오면 로그인 때 받은 기본 토큰으로 돌아가 한 번 더 부르고,
    기본 토큰까지 만료됐으면 출입 화면으로 돌아간다."""
    headers = {"Authorization": f"Bearer {ss.token}"} if ss.token else {}
    r = httpx.request(method, f"{API}{path}", headers=headers, timeout=60, **kw)
    if r.status_code == 401 and ss.token and ss.base:
        ss.token, ss.oauth = ss.base
        ss.base = None
        st.toast("권한 상승(10분)이 끝나 기본 권한으로 돌아왔어요", icon=":material/lock_clock:")
        return api(method, path, **kw)
    if r.status_code == 401 and ss.token:
        ss.login_err = "출입이 만료됐어요. 다시 로그인해 주세요."
        ss.token = ss.user = ss.oauth = None
        _reset_session()
        go("login")
    return r


def get(path: str, default=None):
    try:
        r = api("GET", path)
        return r.json() if r.status_code == 200 else default
    except httpx.HTTPError:
        return default


def persona(username: str) -> dict:
    return next(x for x in PERSONAS if x["username"] == username)


def health() -> dict:
    try:
        return httpx.get(f"{API}/health", timeout=3).json()
    except (httpx.HTTPError, ValueError):
        return {}


def today_of(h: dict) -> dt.date:
    return dt.date.fromisoformat(h["today"]) if h.get("today") else dt.date.today()


# ---------------------------------------------------------------- OAuth 2.1 + PKCE + OIDC
def oauth_login(username: str, password: str, scope: str) -> dict:
    """인가 코드 + PKCE (Day009) 와 id_token 검증 (Day010). 단계마다 기록해 속성 패널에 보여 준다.

    데모 단순화: 운영에서는 브라우저가 인가 서버 로그인 페이지로 이동하고 화면은 비밀번호를 보지 못한다.
    Streamlit Cloud 는 외부 포트가 하나뿐이라 화면 서버가 사용자 에이전트를 겸한다. 흐름(code·verifier·state·nonce·aud)은 스펙 그대로다.
    """
    import secrets

    import jwt as pyjwt

    from app.security.oidc import validate_id_token
    from app.security.pkce import make_challenge, make_verifier

    verifier, state, nonce = make_verifier(), secrets.token_urlsafe(12), secrets.token_urlsafe(12)
    challenge = make_challenge(verifier)
    steps = [("PKCE", f"verifier 생성 → challenge(S256) {challenge[:16]}…")]
    r = httpx.post(f"{AS_URL}/authorize", follow_redirects=False, timeout=10, data={
        "response_type": "code", "client_id": CLIENT_ID, "redirect_uri": REDIRECT_URI, "code_challenge": challenge,
        "code_challenge_method": "S256", "state": state, "nonce": nonce, "scope": scope, "resource": RESOURCE,
        "username": username, "password": password})
    if r.status_code != 302:
        d = r.json().get("detail", {})
        raise PermissionError(d.get("error_description") or d.get("error") if isinstance(d, dict) else str(d))
    loc = httpx.URL(r.headers["location"])
    if loc.params.get("state") != state:
        raise PermissionError("state 불일치 — CSRF 가능성으로 중단")
    code = loc.params["code"]
    steps.append(("인가 코드", f"{code[:12]}… (1회용 · 60초)"))
    r = httpx.post(f"{AS_URL}/token", timeout=10, data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI, "client_id": CLIENT_ID,
        "code_verifier": verifier, "resource": RESOURCE})
    if r.status_code != 200:
        raise PermissionError(f"토큰 교환 실패: {r.json().get('detail')}")
    data = r.json()
    access = pyjwt.decode(data["access_token"], options={"verify_signature": False})
    steps.append(("access_token", f"RS256 · aud={access['aud']} · scope={access['scope']}"))
    jwks = httpx.get(f"{AS_URL}/jwks.json", timeout=10).json()
    idc = validate_id_token(data["id_token"], jwks, access["iss"], CLIENT_ID, nonce)
    steps.append(("id_token 검증", f"서명·iss·aud={idc['aud']}·exp·nonce 통과 → {idc['name']}"))
    return {"token": data["access_token"], "steps": steps, "scope": data["scope"],
            "user": {"username": idc["sub"], "name": idc["name"], "org": access.get("org"), "role": access.get("role")}}


def _reset_session() -> None:
    """사용자별로 달라지는 화면 상태를 모두 비운다 — 용어집도 '볼 수 있는 청크'에서 오므로 사용자가 바뀌면 다시 받는다."""
    ss.messages, ss.last, ss.pending, ss.glossary, ss.audit_try, ss.base = [], None, None, None, False, None


def login(username: str, password: str) -> str | None:
    """로그인: scope 를 비워 인가받으면 인가 서버가 직책별 기본 로그인 scope 를 준다(화면이 사용자의 직책을 미리 알 필요가 없다).
    시연 명부의 출입 버튼도 시연 비밀번호로 이 경로를 그대로 탄다. 성공하면 상담 화면으로 이동(rerun), 실패하면 오류 문구."""
    if not username or not password:
        return "아이디와 비밀번호를 입력하세요"
    try:
        res = oauth_login(username, password, "")
    except (PermissionError, httpx.HTTPError, KeyError) as e:
        return f"로그인 실패 — {e}"
    ss.token, ss.user, ss.oauth = res["token"], res["user"], {"steps": res["steps"], "scope": res["scope"]}
    _reset_session()
    ss.login_err = None
    ss.flash = f"{res['user']['name']} 님, 현장 출입이 확인됐어요. 참석한 회의의 기록만 검색돼요."
    go("chat")
    return None


def step_up(scope_needed: str, password: str) -> str | None:
    """권한 상승(Day016): 비밀번호를 다시 입력받아 403 힌트의 scope 를 더한 토큰을 새로 받는다. 이 토큰은 10분만 유효하다.
    로그인해 둔 화면을 다른 사람이 쓰더라도 민감 권한은 받지 못한다. 성공하면 rerun, 실패하면 오류 문구."""
    try:
        res = oauth_login(ss.user["username"], password, " ".join(sorted(set(scope_needed.split()) | set(BASE_SCOPE.split()))))
    except (PermissionError, httpx.HTTPError) as e:
        return f"권한 상승 실패 — {e}"
    ss.base = ss.base or (ss.token, ss.oauth)   # 10분이 지나면 이 기본 토큰으로 돌아간다
    ss.token, ss.oauth = res["token"], {"steps": res["steps"], "scope": res["scope"]}
    st.rerun()
    return None


def logout() -> None:
    ss.token = ss.user = ss.oauth = None
    _reset_session()
    go("landing")


def clear_history() -> None:
    api("DELETE", "/history")
    ss.messages, ss.last = [], None
    st.rerun()


def stream_chat(question: str):
    """SSE(/chat/stream) 수신: meta 이벤트는 holder 에, token 은 제너레이터로 흘려보낸다."""
    holder: dict = {}

    def gen():
        with httpx.stream("POST", f"{API}/chat/stream", json={"question": question},
                          headers={"Authorization": f"Bearer {ss.token}"}, timeout=60) as r:
            if r.status_code != 200:
                holder["error"] = (r.status_code, r.read().decode("utf-8", "ignore"))
                return
            event = None
            for line in r.iter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    data = json.loads(line[5:].strip())
                    if event == "meta":
                        holder["meta"] = data
                    elif event == "token":
                        yield data
    return gen, holder


def glossary() -> dict[str, str]:
    if ss.glossary is None:
        ss.glossary = {t["term"]: t["meaning"] for t in (get("/glossary", {}) or {}).get("terms", [])}
    return ss.glossary


@st.cache_data(ttl=60, show_spinner=False)
def _report(token: str) -> dict | None:
    r = httpx.get(f"{API}/eval/report", headers={"Authorization": f"Bearer {token}"}, timeout=30)
    return r.json() if r.status_code == 200 else None


def report() -> dict | None:
    return _report(ss.token)
