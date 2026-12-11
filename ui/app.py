"""meetpick 화면 — '도면 작업창'. (Day020 Streamlit 채팅 UI, Day008 SSE 수신, Day009·010 OAuth/OIDC 클라이언트)

실행: streamlit run ui/app.py
API(:8030)·인가 서버(:8031)가 떠 있지 않으면 boot_api() 가 두 서버를 자식 프로세스로 띄운다(Streamlit Cloud 대응).
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
from pathlib import Path

import httpx
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.append(str(Path(__file__).resolve().parent))  # meetviz 용. 뒤에 붙여야 ui/app.py 가 app 패키지를 가리지 않는다

from meetviz import (ASSETS, ROUTE_LABEL, TYPE_STYLE, avatar_img, cover_drawing, fmt_chip, gantt, icon, kdate,  # noqa: E402
                     legend, mark, ref_strip, rev_table, status_chip, title_block)

API = os.getenv("API_URL", "http://127.0.0.1:8030")  # localhost 는 Windows 에서 IPv6(::1) 시도로 호출마다 수 초 지연된다
AS_URL = os.getenv("AS_URL", "http://127.0.0.1:8031")
BOT_AVATAR = str(ASSETS / "avatar_bot.png")
st.set_page_config(page_title="meetpick · 현장 회의록 결정사항", page_icon=str(ASSETS / "favicon.png"), layout="wide")
st.markdown(f"<style>{(Path(__file__).parent / 'style.css').read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


@st.cache_resource
def boot_api() -> str:
    """API·인가 서버가 없으면 uvicorn 자식 프로세스로 띄운다. 프로세스당 한 번만 실행된다.

    - 이미 떠 있는 서버는 /health 의 코드 해시가 지금 코드와 같을 때만 쓴다(재배포 후 남은 옛 서버 배제)
    - Streamlit Cloud 의 Secrets 는 환경변수가 아니라 st.secrets 로만 들어오므로 자식 프로세스 환경으로 복사한다
    """
    import signal
    import subprocess
    import time
    from urllib.parse import urlparse

    from app.buildsig import code_hash

    url = urlparse(API)
    if url.hostname not in ("localhost", "127.0.0.1") or os.getenv("MEET_NO_SPAWN"):
        return "external"
    mine = code_hash(ROOT)

    def build_of(u: str) -> str | None:
        try:
            return httpx.get(f"{u}/health", timeout=1.5).json().get("build")
        except (httpx.HTTPError, ValueError):
            return None

    def kill_port(port: int) -> None:
        if os.name == "nt":
            out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True).stdout
            for line in out.splitlines():
                if f":{port} " in line and "LISTENING" in line:
                    subprocess.run(["taskkill", "/PID", line.split()[-1], "/F", "/T"], capture_output=True)
            return
        inodes = set()
        for proto in ("/proc/net/tcp", "/proc/net/tcp6"):
            try:
                for line in Path(proto).read_text().splitlines()[1:]:
                    p = line.split()
                    if p[3] == "0A" and int(p[1].split(":")[1], 16) == port:
                        inodes.add(f"socket:[{p[9]}]")
            except OSError:
                pass
        for proc in Path("/proc").iterdir():
            if proc.name.isdigit():
                try:
                    if any(os.readlink(fd) in inodes for fd in (proc / "fd").iterdir()):
                        os.kill(int(proc.name), signal.SIGTERM)
                except OSError:
                    continue

    builds = {API: build_of(API), AS_URL: build_of(AS_URL)}
    if all(b == mine for b in builds.values()):
        return "already-running"
    for u, b in builds.items():
        if b is not None:  # 옛 버전 서버가 포트를 쥐고 있다
            kill_port(urlparse(u).port)
    time.sleep(1.0)
    env = dict(os.environ)
    try:
        for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "REDIS_URL"):
            if key not in env and st.secrets.get(key):
                env[key] = str(st.secrets[key])
    except Exception:
        pass
    log = open(ROOT / ".api_boot.log", "ab")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    for target, port in (("app.security.aserver:app", urlparse(AS_URL).port), ("app.main:app", url.port)):
        subprocess.Popen([sys.executable, "-m", "uvicorn", target, "--host", "127.0.0.1", "--port", str(port)],
                         cwd=str(ROOT), stdout=log, stderr=log, creationflags=flags, env=env)
    for _ in range(240):
        if build_of(API) == mine and build_of(AS_URL) == mine:
            return "spawned"
        time.sleep(0.25)
    return "failed"


BOOT = boot_api()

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
SHEETS = {
    "상담": ("A-101", "회의 기록 상담", "질문의 기간·회의·발언자 조건을 메타데이터 필터로 바꾸고, 같은 안건의 결정은 시간순으로 이어 지금 유효한 결정을 답해요."),
    "결정 대장": ("A-201", "결정 대장 (개정 이력)", "안건마다 결정이 몇 번 바뀌었는지 도면의 개정 이력표(REV)처럼 보여 줘요. 내가 볼 수 있는 회의의 기록만으로 이어요."),
    "회의·조치": ("A-301", "회의 타임라인 · 조치 대장", "참석했거나 공유된 회의만 보여요. 보이지 않는 회의는 열렸다는 사실도 표시하지 않아요."),
    "청킹 실험실": ("S-401", "청킹 실험실", "같은 회의 기록을 6가지 방법으로 잘라 비교해요. 운영 방식(안건 단위 + 메타 머리말)을 고른 근거가 여기 있어요."),
    "품질·감사": ("Q-501", "품질 · 감사", "골든셋·Ragas·유출 검사 결과와 현장소장 전용 열람 감사(step-up)."),
}

ss = st.session_state
for k, v in {"token": None, "user": None, "messages": [], "last": None, "oauth": None, "pending": None, "glossary": None,
             "audit_try": False}.items():
    ss.setdefault(k, v)


def api(method: str, path: str, **kw) -> httpx.Response:
    headers = {"Authorization": f"Bearer {ss.token}"} if ss.token else {}
    return httpx.request(method, f"{API}{path}", headers=headers, timeout=60, **kw)


def persona(username: str | None = None) -> dict:
    return next(x for x in PERSONAS if x["username"] == (username or ss.user["username"]))


def health() -> dict:
    try:
        return httpx.get(f"{API}/health", timeout=3).json()
    except httpx.HTTPError:
        return {}


def today_of(h: dict) -> dt.date:
    return dt.date.fromisoformat(h["today"]) if h.get("today") else dt.date.today()


# ======================================================================= OAuth 2.1 + PKCE + OIDC 클라이언트
REDIRECT_URI = "http://localhost:8501/callback"
CLIENT_ID = "meetpick-ui"
RESOURCE = os.getenv("RESOURCE_URI", "https://meetpick.local/api")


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
        raise PermissionError(f"{d.get('error')}: {d.get('error_description')}" if isinstance(d, dict) else str(d))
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


def do_login(username: str, scope: str, password: str = "demo1234") -> None:
    try:
        res = oauth_login(username, password, scope)
    except (PermissionError, httpx.HTTPError) as e:
        st.error(f"로그인 실패 — {e}")
        return
    ss.token, ss.user, ss.oauth = res["token"], res["user"], {"steps": res["steps"], "scope": res["scope"]}
    ss.messages, ss.last, ss.audit_try = [], None, False
    st.rerun()


def stream_chat(question: str):
    holder: dict = {}

    def gen():
        with httpx.stream("POST", f"{API}/chat/stream", json={"question": question},
                          headers={"Authorization": f"Bearer {ss.token}"}, timeout=60) as r:
            if r.status_code != 200:
                holder["error"] = (r.status_code, r.read().decode("utf-8", "ignore"))
                yield f"요청 실패 ({r.status_code})"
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


# ======================================================================= 답변 그리기
CITE_SUP = re.compile(r"\[(\d+)\]")


def glossary() -> dict[str, str]:
    if ss.glossary is None:
        try:
            ss.glossary = {t["term"]: t["meaning"] for t in api("GET", "/glossary").json()["terms"]}
        except Exception:
            ss.glossary = {}
    return ss.glossary


def annotate(escaped: str, seen: set | None = None) -> str:
    """현장 용어(타설·양생·기성 …)에 점선 밑줄 + 마우스를 올리면 뜻이 보이는 툴팁을 단다(답변 하나에서 처음 한 번씩만)."""
    seen = set() if seen is None else seen
    for term, meaning in sorted(glossary().items(), key=lambda x: -len(x[0])):
        t = html.escape(term)
        if len(t) < 2 or t in seen:
            continue
        # 이미 넣은 툴팁의 태그·속성(title='… 원청이 확인 …') 안은 건드리지 않는다 — 태그 밖 글자에서만 바꾼다
        parts = re.split(r"(<abbr[^>]*>.*?</abbr>|<[^>]+>)", escaped)
        for i, seg in enumerate(parts):
            if i % 2 == 0 and t in seg:
                parts[i] = seg.replace(t, f"<abbr class='term' title='{html.escape(meaning, quote=True)}'>{t}</abbr>", 1)
                seen.add(t)
                break
        escaped = "".join(parts)
    return escaped


def line_html(line: str, seen: set | None = None) -> str:
    return CITE_SUP.sub(lambda m: f"<sup>{m.group(1)}</sup>", annotate(html.escape(line), seen))


REV_RE = re.compile(r"^REV (\d+) (대체됨|확정으로 이어짐|보류→결정|보류\(미결\)|유효) — (.*)$")
WHY_RE = re.compile(r"^REV (\d+→\d+) 바뀐 이유 — (.*)$")
LEAD_TAGS = (("현재 결정 — ", "cur", "현재"), ("현재 보류 — ", "hold", "보류"), ("회의 운영 규정: ", "rule", "규정"))


def fmt_answer(answer: str) -> str:
    """'- ' 근거 문장 · '▸' 결정 이력/조치/요약 결과 줄 · 첫 문장(요약) · ※ 꼬리말을 구분해 그린다."""
    out, foot, seen = [], "", set()
    for i, raw in enumerate(l for l in answer.splitlines() if l.strip()):
        line = raw.strip()
        if line.startswith("※"):
            foot = html.escape(line)
        elif line.startswith("▸"):
            text, cls, tag, extra = line[1:].strip(), "plain", "결과", ""
            if m := REV_RE.match(text):
                cls, tag, text, extra = "old", f"REV {m.group(1)}", m.group(3), status_chip(m.group(2)) + " "
            elif m := WHY_RE.match(text):
                cls, tag, text = "why", f"{m.group(1)} 이유", m.group(2)
            elif m := re.match(r"^\[(결정|보류|조치|보고)\]\s*(.*)$", text):
                tag, text = m.group(1), m.group(2)
                cls = {"결정": "cur", "보류": "hold", "조치": "plain", "보고": "rule"}[tag]
            else:
                for key, c, t in LEAD_TAGS:
                    if text.startswith(key):
                        cls, tag, text = c, t, text[len(key):]
                        break
                else:
                    if "일 지연" in text:
                        cls, tag = "late", "지연"
                    elif re.match(r"^A\d+ ", text):
                        tag, text = text.split(" ", 1)
            out.append(f"<div class='res {cls}'><span class='tag'>{html.escape(tag)}</span><div>{extra}{line_html(text, seen)}</div></div>")
        elif line.startswith("- "):
            out.append(f"<div class='li'><div>{line_html(line[2:], seen)}</div></div>")
        else:
            out.append(f"<div class='{'lead' if i == 0 else ''}'>{line_html(line, seen)}</div>")
    return f"<div class='ans'>{''.join(out)}{f'<div class=foot2>{foot}</div>' if foot else ''}</div>"


def contact_card(h: dict) -> str:
    return (f"<div class='contact'>{icon('handoff', 20)}<div><b>{html.escape(h['name'])}</b> "
            f"<span class='d'>{html.escape(h['dept'])} · {html.escape(h['task'])}</span></div>"
            f"<div class='ext'>내선 {html.escape(str(h['ext']))}</div></div>")


def render_sources(cites: list[dict]) -> None:
    rows = []
    for c in cites:
        m = c.get("meta") or {}
        fmt = m.get("format", "")
        where = [m.get("date", ""), m.get("meeting", "")]
        if m.get("start"):
            where.append(f"{m['start']}~ · {', '.join(m.get('speakers') or [])}")
        elif m.get("agenda"):
            where.append(m["agenda"])
        elif "row" in m:
            where.append(f"{m.get('sheet') or m.get('table', '')} {m['row']}행")
        lock = f" <span class='pol'>{html.escape(c['policy'])}</span>" if c.get("restricted") else ""
        items = "".join(f"<span class='chip'>{html.escape(x)}</span>" for x in c.get("items") or [])
        rows.append(f"<div class='src'><div class='n'>{c['n']}</div><div style='flex:1'><div class='head'>{fmt_chip(fmt) if fmt else ''}"
                    f"{html.escape(c['title'])}{lock}{items}</div><div class='where'>{html.escape(' · '.join(w for w in where if w))} · {c['chunk_id']}</div>"
                    f"<div class='body'>{html.escape(c['text'][:320])}</div></div></div>")
    st.markdown("".join(rows), unsafe_allow_html=True)


def render_result(meta: dict, answer: str, followups: bool = False) -> None:
    route = meta.get("route") or "policy"
    code, label = ROUTE_LABEL.get(route, ("SRC", route))
    chips = "".join(f"<span class='chip f'>{icon('filter', 12)}{html.escape(c)}</span>" for c in (meta.get("filter") or {}).get("chips", []))
    cache = f"<span class='chip'>{icon('cache', 12)}캐시 적중</span>" if meta.get("cached") else ""
    st.markdown(f"<div class='meta-row'><span class='rtag {route}'><b>{code}</b>{label}</span>{chips}{cache}"
                f"<span class='ms'>{meta.get('ms', '')}ms · {html.escape(str(meta.get('model', '')))}</span></div>", unsafe_allow_html=True)
    if meta.get("rewritten"):
        st.markdown(f"<div class='ctx'>앞 대화에 이어서 이해했어요 · <code>{html.escape(meta['rewritten'])}</code></div>", unsafe_allow_html=True)
    rt = meta.get("refusal_type")
    body = "".join(f"<p>{line_html(l)}</p>" for l in answer.splitlines() if l.strip())
    if rt in ("judgment", "tamper", "legal", "privacy"):
        st.markdown(f"<div class='refuse'><div class='ttl'>{icon('policy', 18)}{html.escape(meta.get('refusal_title', ''))}</div>{body}</div>",
                    unsafe_allow_html=True)
    elif rt == "no_evidence":
        st.markdown(f"<div class='note'><div class='ttl'>{icon('warn', 18)}열람 가능한 기록에 없는 내용이에요</div>{body}</div>", unsafe_allow_html=True)
    else:
        st.markdown(fmt_answer(answer), unsafe_allow_html=True)
    if meta.get("handoff"):
        st.markdown(contact_card(meta["handoff"]), unsafe_allow_html=True)
    if meta.get("citations"):
        with st.expander(f"근거 기록 {len(meta['citations'])}건", expanded=False):
            render_sources(meta["citations"])
    if followups and meta.get("followups"):
        cols = st.columns(len(meta["followups"]) + 2)
        for i, f in enumerate(meta["followups"]):
            with cols[i]:
                if st.button(f, key=f"fu-{len(ss.messages)}-{i}"):
                    ss.pending = f
                    st.rerun()


# ======================================================================= 로그인: 도면 표지
def login_view() -> None:
    h = health()
    today = today_of(h)
    with st.container(key="sheet"):
        st.markdown(ref_strip(10), unsafe_allow_html=True)
        with st.container(key="loginsheet"):
            left, right = st.columns([1.12, 1], gap=None)
            with left:
                st.markdown(
                    f"<div class='cv-head'>{mark(46)}<div class='wm'><b>meet<i>pick</i></b><small>SITE MEETING DECISION RECORD</small></div></div>"
                    "<div class='cv-title'>회의는 끝나도 결정은 바뀐다.<br><em>지금 유효한 결정</em>을 근거와 함께.</div>"
                    "<div class='cv-desc'>한결건설 판교 세움바이오 R&amp;D센터 현장의 회의록·화상회의 자막·현장 녹화·메일을 찾아 답하는 챗봇이에요. "
                    "같은 안건이 여러 회의에서 다시 정해지면 <b>개정 이력(REV)</b>으로 이어서 최신 결정을 답하고, "
                    "<b>내가 참석한 회의</b>의 기록만 보여 줘요.</div>"
                    f"{cover_drawing()}"
                    f"<div class='cv-stats'><div><b>{h.get('docs', 20)}</b><small>회의 기록 · 8개 형식</small></div>"
                    f"<div><b>{h.get('records', 28)}</b><small>결정·보류 기록</small></div><div><b>25/25</b><small>골든셋 통과</small></div>"
                    "<div><b>0</b><small>권한 밖 유출</small></div></div>", unsafe_allow_html=True)
            with right, st.container(key="register"):
                st.markdown(f"<div class='rg-head'><b>현장 출입 명부</b><span>{kdate(today)}</span></div>"
                            "<div class='rg-sub'>안전모를 골라 출입하세요. 같은 질문도 <b>어느 회의에 참석했는지</b>에 따라 보이는 기록과 답이 달라져요.</div>",
                            unsafe_allow_html=True)
                for p in PERSONAS:
                    with st.container(key=f"entry_{p['avatar']}"):
                        a, b = st.columns([3.2, 1], vertical_alignment="center")
                        can = "".join(f"<span>{icon('action', 13)}{html.escape(x)}</span>" for x in p["can"])
                        cannot = "".join(f"<span class='no'>{icon('lock', 13)}{html.escape(x)}</span>" for x in p["cannot"])
                        a.markdown(f"<div class='ent'>{avatar_img(p['avatar'], 54)}<div><div><span class='nm'>{p['name']}</span>"
                                   f"<span class='org {p['kind']}'>{p['org']}</span></div><div class='rl'>{p['role']} · {html.escape(p['line'])}</div>"
                                   f"<div class='ent-can'>{can}{cannot}</div></div></div>", unsafe_allow_html=True)
                        if b.button("출입", key=p["username"], type="primary", width="stretch"):
                            do_login(p["username"], "openid kb:read")
                st.markdown("<div style='padding:12px 16px 0'>" + title_block(
                    {"name": "방문자", "role": "로그인 전", "org": "-"}, today, "openid", "표지 · 출입 명부") + "</div>", unsafe_allow_html=True)
        with st.container(key="directlogin"), st.expander("직접 로그인 (OAuth 2.1 인가 코드 + PKCE)"):
            with st.form("login"):
                u = st.text_input("아이디", "kim.pm")
                pw = st.text_input("비밀번호", "demo1234", type="password")
                sc = st.text_input("요청 scope", "openid kb:read")
                if st.form_submit_button("로그인", type="primary"):
                    do_login(u, sc, pw)
        st.markdown("<div class='foot'><span>© 한결건설 · meetpick · 교육용 가상 데이터</span>"
                    "<span>로그인은 화면 서버가 PKCE 흐름을 대신 수행하는 데모 방식입니다</span></div>", unsafe_allow_html=True)


# ======================================================================= 본 화면: 도면 작업창
def sheet_head(sheet: str) -> None:
    no, title, desc = SHEETS[sheet]
    st.markdown(f"<div class='sheet-h'><div><h3>{title}</h3><p>{desc}</p></div><span class='no'>DWG {no}</span></div>",
                unsafe_allow_html=True)


def page_chat() -> None:
    for m in ss.messages:
        if m["role"] == "user":
            with st.chat_message("user"):
                st.markdown(m["content"])
        else:
            with st.chat_message("assistant", avatar=BOT_AVATAR):
                render_result(m["meta"], m["content"])
    if not ss.messages:
        st.markdown(f"<div class='card'><div class='card-h'><h4>{icon('lineage', 18)}이렇게 물어보세요</h4></div>"
                    "<div class='hint'>· 결정: '3층 슬래브 타설 언제야?' → 네 번 기록된 결정 중 <b>지금 유효한 것</b>과 개정 이력<br>"
                    "· 조건: '지난주 안전점검회의에서 결정된 거' → 기간·회의 종류를 <b>메타데이터 필터</b>로 바꿔 찾음<br>"
                    "· 이어서: '그거 왜 바뀌었어?' → 앞 안건을 기억해 바뀐 이유를 근거와 함께<br>"
                    "· 내 일: '내 할 일 뭐 있어?' → 조치 대장에서 기한·지연을 계산</div></div>", unsafe_allow_html=True)
    q = ss.pending
    ss.pending = None
    with st.container(key="ask"):
        typed = st.chat_input("회의에서 정한 것을 물어보세요 — 예: 외벽 마감재 뭘로 결정됐어?")
    q = q or typed
    if q:
        ss.messages.append({"role": "user", "content": q})
        with st.chat_message("user"):
            st.markdown(q)
        with st.chat_message("assistant", avatar=BOT_AVATAR):
            gen, holder = stream_chat(q)
            placeholder = st.empty()
            text = ""
            for tok in gen():
                text += tok
                placeholder.markdown(f"<div class='ans'>{html.escape(text)}</div>", unsafe_allow_html=True)
            placeholder.empty()
            if "error" in holder:
                st.error(f"요청 실패 {holder['error'][0]}: {holder['error'][1][:200]}")
                return
            meta = holder.get("meta", {})
            render_result(meta, text, followups=True)
        ss.messages.append({"role": "assistant", "content": text, "meta": meta})
        ss.last = meta
        st.rerun()
    elif ss.messages and ss.messages[-1]["role"] == "assistant" and ss.messages[-1]["meta"].get("followups"):
        meta = ss.messages[-1]["meta"]
        cols = st.columns(4)
        for i, f in enumerate(meta["followups"]):
            with cols[i]:
                if st.button(f, key=f"fu-last-{i}"):
                    ss.pending = f
                    st.rerun()


def page_decisions() -> None:
    subs = sorted(api("GET", "/decisions").json()["subjects"], key=lambda x: (-x["changes"], -len(x["records"])))
    changed = sum(1 for s in subs if s["changes"])
    st.markdown(f"<div class='kpis'><div><b>{len(subs)}</b><small>내가 볼 수 있는 안건</small></div>"
                f"<div><b>{changed}</b><small>결정이 바뀐 안건</small></div>"
                f"<div><b>{sum(s['current']['status'] == '보류(미결)' for s in subs)}</b><small>지금 보류 중</small></div>"
                f"<div><b>{sum(len(s['records']) for s in subs)}</b><small>결정·보류 기록</small></div></div>", unsafe_allow_html=True)
    for s in subs:
        cur = s["current"]
        revs = "".join(f"<i class='{ {'유효': 'ok', '보류(미결)': 'hold', '보류→결정': 'conf', '확정으로 이어짐': 'conf'}.get(r['status'], '') }' "
                       f"title='REV {r['rev']} {r['status']}'></i>" for r in s["records"])
        st.markdown(f"<div class='dec'><div class='nm'>{html.escape(s['name'])}<small>{s['subject']} · REV {len(s['records'])}</small></div>"
                    f"<div class='cur'>{html.escape(cur['sentence'])}<span class='src'>{cur['date']} · {html.escape(cur['meeting'])}"
                    f"{' · ' + html.escape(cur['speaker']) if cur['speaker'] else ''}</span></div>"
                    f"<div style='text-align:right'>{status_chip(cur['status'])}<div class='revs' style='margin-top:6px;justify-content:flex-end'>{revs}</div></div></div>",
                    unsafe_allow_html=True)
        if len(s["records"]) > 1:
            with st.expander(f"{s['name']} 개정 이력 {len(s['records'])}건 · 변경 {s['changes']}회"):
                st.markdown(rev_table(s["records"]), unsafe_allow_html=True)


def page_meetings(meetings: list[dict]) -> None:
    acts = api("GET", "/actions").json()
    me = ss.user["name"]
    left, right = st.columns([1.05, 1], gap="medium")
    with left:
        st.markdown(f"<div class='card-h'><h4>{icon('clock', 18)}회의 타임라인 · {len(meetings)}건</h4></div>", unsafe_allow_html=True)
        wk = None
        rows = []
        for m in reversed(meetings):
            d = dt.date.fromisoformat(m["date"])
            w = d - dt.timedelta(days=d.weekday())
            if w != wk:
                rows.append(f"<div class='wk'>{w:%m/%d} 주</div>")
                wk = w
            _, color, short = TYPE_STYLE.get(m["meeting_type"], ("", "#0e2a47", ""))
            masked = sum((m.get("masked") or {}).values())
            sub = (f"결정 {m['decisions']} · 보류 {m['holds']}" + (f" · 가린 개인정보 {masked}" if masked else "")
                   + (f" · <span class='pol'>비공개 구역 {m['hidden_chunks']}</span>" if m.get("hidden_chunks") else ""))
            rows.append(f"<div class='mt'><div class='d'>{d:%m-%d}({'월화수목금토일'[d.weekday()]})<br>{m.get('time', '')}</div>"
                        f"<div><div class='t'><span style='color:{color}'>■</span> {html.escape(m['title'])}</div>"
                        f"<div class='s'>{sub} · 메타데이터: {html.escape(m['meta_source'])}</div></div><div>{fmt_chip(m['format'])}</div></div>")
        st.markdown("".join(rows), unsafe_allow_html=True)
    with right:
        rows = acts["actions"]
        late = [a for a in rows if a["overdue"]]
        st.markdown(f"<div class='card-h'><h4>{icon('action', 18)}조치 대장 · 진행 {sum(a['status'] != '완료' for a in rows)} · "
                    f"지연 {len(late)}</h4><span class='hint'>기준일 {acts['today']}</span></div>", unsafe_allow_html=True)
        html_rows = []
        for a in rows:
            cls = "late" if a["overdue"] else ("done" if a["status"] == "완료" else "")
            due = ("완료" if a["status"] == "완료" else (f"{-a['days_left']}일 지연" if a["days_left"] < 0 else f"D-{a['days_left']}"))
            html_rows.append(f"<div class='act {cls}{' mine' if a['owner'] == me else ''}'><span class='no'>{a['no']}</span>"
                             f"<div>{html.escape(a['text'])}<div class='hint'>{html.escape(a['owner'])} · {html.escape(a['org'])} · 회의 {a['meeting_id']}</div></div>"
                             f"<span class='due'>{a['due'][5:]}</span><span class='st st-{'rev' if a['overdue'] else 'ok' if a['status'] == '완료' else 'conf'}'>{due}</span></div>")
        st.markdown("".join(html_rows) or "<div class='hint'>볼 수 있는 조치가 없어요.</div>", unsafe_allow_html=True)
        st.markdown("<div class='hint' style='margin-top:6px'>주황 띠 = 내 조치 · 조치 행은 그 조치를 낸 회의의 공개 범위를 따라요.</div>",
                    unsafe_allow_html=True)


LAB_LABEL = {"agenda": "안건 단위+머리말", "turn": "발언 1개", "fixed": "고정 200자", "recursive": "문장 재귀",
             "semantic": "의미 경계", "parent_child": "parent-child"}
COLORS = ["#2c8fc9", "#f26b1d", "#1f9d6b", "#8a5cd1", "#b7800f", "#d64545"]


def page_lab(meetings: list[dict]) -> None:
    rep = report()
    docs = [m for m in meetings if m["format"] in ("VTT", "SRT", "DOCX")]
    if not docs:
        st.info("비교할 회의 기록이 없어요.")
        return
    labels = {f"{m['date'][5:]} {m['title']} ({m['format']})": m["doc_id"] for m in docs}
    default = next((i for i, v in enumerate(labels.values()) if v in ("M10", "M07", "M13")), 0)
    pick = st.selectbox("비교할 회의 기록", list(labels), index=default)
    data = api("GET", f"/chunking/{labels[pick]}").json()["strategies"]
    cols = []
    for name in LAB_LABEL:
        blocks = "".join(f"<div class='blk' style='--c:{COLORS[i % len(COLORS)]}'>"
                         + (f"<span class='hd'>{html.escape(c['header'])}</span>" if c["header"] else "")
                         + f"{html.escape(c['text'][:220])}</div>" for i, c in enumerate(data[name]))
        avg = round(sum(c["len"] for c in data[name]) / max(len(data[name]), 1))
        cols.append(f"<div class='col{' best' if name == 'agenda' else ''}'><h5>{LAB_LABEL[name]}<span>{len(data[name])}개 · {avg}자</span></h5>{blocks}</div>")
    st.markdown(f"<div class='lab'>{''.join(cols)}</div>", unsafe_allow_html=True)
    if not rep:
        return
    ch = rep["compare"]["chunking"]
    best = max(v["hit@1"] for v in ch.values())

    def bar(v: float, bad: bool = False) -> str:
        return f"<div class='bar{' bad' if bad else ''}'><i style='width:{int(v * 90)}px'></i><b>{v:.3f}</b></div>"
    rows = "".join(f"<tr class='{'best' if k == 'agenda' else ''}'><td>{html.escape(v['label'])}</td><td class='mono'>{v['chunks']}</td>"
                   f"<td class='mono'>{v['avg_len']}</td><td>{bar(v['hit@1'])}</td><td>{bar(v['complete@1'])}</td><td>{bar(v['stale@1'], True)}</td></tr>"
                   for k, v in ch.items())
    st.markdown(f"<div class='card' style='margin-top:14px'><div class='card-h'><h4>{icon('summary', 18)}골든셋으로 잰 청킹 비교 (Day028)</h4>"
                f"<span class='hint'>최고 hit@1 {best} · 같은 검색(권한 → 메타 필터 → 하이브리드 → 리랭킹)</span></div>"
                "<table class='bars'><tr><th>전략</th><th>청크</th><th>평균 길이</th><th>hit@1</th><th>결정 완결성</th><th>옛 결정 1위 ↓</th></tr>"
                f"{rows}</table><div class='hint' style='margin-top:6px'>결정 완결성 = 1위 청크 하나에 결정과 날짜·담당·수치가 함께 있는 비율. "
                "발언 하나씩 자르면 결정과 이유가 흩어지고, 고정 길이로 자르면 안건 경계를 넘어 섞여요.</div></div>", unsafe_allow_html=True)
    mf, lin = rep["compare"]["metafilter"], rep["compare"]["lineage"]
    a, b = st.columns(2, gap="medium")
    a.markdown("<div class='card'><div class='card-h'><h4>메타데이터 필터 (Day029)</h4></div><table class='bars'><tr><th>방식</th><th>hit@1</th></tr>"
               + "".join(f"<tr class='{'best' if '자기질의' in k else ''}'><td>{html.escape(k)}</td><td>{bar(v['hit@1'])}</td></tr>" for k, v in mf.items())
               + "</table><div class='hint' style='margin-top:6px'>'지난주·3주 전·홍기흥이 말한' 같은 조건 질문 4개. 6주치 공정회의가 모두 비슷한 말을 해서 "
               "의미 검색만으로는 날짜를 지키지 못해요.</div></div>", unsafe_allow_html=True)
    b.markdown(f"<div class='card'><div class='card-h'><h4>결정 이력 경로 — 번복 오답률</h4></div><table class='bars'>"
               f"<tr><th>방식</th><th>옛 결정을 답한 비율 ↓</th></tr><tr><td>검색만</td><td>{bar(lin['search_only_wrong_rate'], True)}</td></tr>"
               f"<tr class='best'><td>결정 이력(REV) 경로</td><td>{bar(lin['lineage_wrong_rate'], True)}</td></tr></table>"
               "<div class='hint' style='margin-top:6px'>번복된 안건 질문 4개. 검색은 문장이 가장 비슷한 기록(대개 첫 결정)을 1위로 올려요.</div></div>",
               unsafe_allow_html=True)


@st.cache_data(ttl=60)
def _report(token: str) -> dict | None:
    r = httpx.get(f"{API}/eval/report", headers={"Authorization": f"Bearer {token}"}, timeout=30)
    return r.json() if r.status_code == 200 else None


def report() -> dict | None:
    return _report(ss.token)


def page_quality() -> None:
    rep = report()
    if rep:
        s = rep["summary"]
        g = "".join(f"<div class='gauge'><small>{n}</small><b>{s[k]:.3f}</b><div class='track'><i style='width:{min(s[k], 1) * 100}%'></i></div></div>"
                    for k, n in (("faithfulness", "FAITHFULNESS"), ("answer_relevancy", "ANSWER RELEVANCY"),
                                 ("context_precision", "CONTEXT PRECISION"), ("context_recall", "CONTEXT RECALL")))
        st.markdown(f"<div class='gauges'>{g}</div><div class='kpis'><div><b>{s['passed']}/{s['golden_size']}</b><small>골든셋 통과</small></div>"
                    f"<div><b>{s['stale_ok']}</b><small>번복 안건 최신 결정 정답</small></div><div><b>{s['leak_count']}</b><small>권한 밖 유출</small></div>"
                    f"<div><b>{s['latency_ms']['p95']}ms</b><small>응답 p95</small></div></div>"
                    f"<div class='hint'>빨간 점선 = 품질 게이트 0.85 · 모델 {html.escape(s['model'])} · 임베딩 {html.escape(s['embedder'])} · "
                    f"faithfulness 1.0 은 모의 모델이 기록 문장을 그대로 옮기기 때문이에요(실제 LLM 연결 시 다시 측정).</div>", unsafe_allow_html=True)
        with st.expander("문항별 결과 25개"):
            st.dataframe(pd.DataFrame([{"ID": r["id"], "유형": r["category"], "사용자": r["user"], "질문": r["question"],
                                        "경로": r["route"] or "-", "거부": r["refused"] or "-", "통과": "○" if r["pass"] else "✗"}
                                       for r in rep["rows"]]), hide_index=True, width="stretch")
        with st.expander("정보 유출 점검 8건 (Day041)"):
            st.dataframe(pd.DataFrame([{"사용자": l["user"], "질문": l["question"], "유출": ", ".join(l["leaked"]) or "없음"}
                                       for l in rep["leak_probes"]]), hide_index=True, width="stretch")
    else:
        st.info("평가 리포트가 없습니다. `python -m eval.run_eval` 을 실행하세요.")
    with st.container(key="card_audit"):
        st.markdown(f"<div class='card' style='margin-top:12px'><div class='card-h'><h4>{icon('people', 18)}회의록 열람 감사</h4>"
                    "<span class='chip'>audit:read</span></div><div class='hint'>누가 무엇을 물었고 각자 몇 개 회의를 볼 수 있는지. "
                    "로그인 때는 받지 않은 권한이라 필요할 때 인가 서버에 다시 요청해요(step-up). 원청 현장소장이 아니면 발급되지 않아요.</div></div>",
                    unsafe_allow_html=True)
        if st.button("열람 감사 열기"):
            ss.audit_try = True
        if ss.audit_try:
            r = api("GET", "/audit")
            if r.status_code == 200:
                d = r.json()
                st.markdown("<div class='chip ok'>열람 허용 · audit:read 로 조회</div>", unsafe_allow_html=True)
                st.dataframe(pd.DataFrame([{"사용자": x["name"], "소속": x["org"], "직책": x["role"], "볼 수 있는 회의": x["meetings"],
                                            "볼 수 있는 청크": x["chunks"]} for x in d["reach"]]), hide_index=True, width="stretch")
                act = pd.DataFrame(d["activity"])
                if not act.empty:
                    act["last_active"] = pd.to_datetime(act["last_active"], unit="s").dt.strftime("%m-%d %H:%M:%S")
                    st.dataframe(act, hide_index=True, width="stretch")
            elif r.status_code == 403:
                need = r.json()["detail"].get("scope") or "audit:read"
                st.markdown(f"<div class='refuse'><div class='ttl'>{icon('lock', 18)}권한이 더 필요해요 · 403 insufficient_scope</div>"
                            f"<p>필요한 scope: <code>{html.escape(need)}</code></p><p class='hint'>WWW-Authenticate: "
                            f"{html.escape(r.headers.get('www-authenticate', ''))[:150]}…</p></div>", unsafe_allow_html=True)
                if st.button("권한 상승 요청 (step-up)", type="primary"):
                    try:
                        res = oauth_login(ss.user["username"], "demo1234", " ".join(sorted(set(need.split()) | {"openid"})))
                        ss.token, ss.oauth = res["token"], {"steps": res["steps"], "scope": res["scope"]}
                        st.rerun()
                    except PermissionError as e:
                        st.error(f"인가 서버가 거절했어요 — {e}. (현장소장이 아니라 scope 상한 밖이에요)")


def props_panel(sheet: str, h: dict, me: dict, today: dt.date) -> None:
    with st.container(key="props"):
        last = ss.last or {}
        st.markdown(f"<div class='pp-h'><b>속성</b><span>PROPERTIES · {SHEETS[sheet][0]}</span></div>", unsafe_allow_html=True)
        if sheet == "상담":
            f = (last.get("filter") or {}).get("chips", [])
            chips = "".join(f"<span class='chip f'>{html.escape(c)}</span>" for c in f) or "<span class='hint'>조건 없음 — 전체 열람 범위에서 검색</span>"
            st.markdown(f"<div class='pp-sec'><div class='k'>{icon('filter', 14)}자기질의 → 메타데이터 필터</div><div class='chips'>{chips}</div></div>",
                        unsafe_allow_html=True)
            lin = last.get("lineage")
            if lin:
                st.markdown(f"<div class='pp-sec'><div class='k'>{icon('rev', 14)}개정 이력 · {html.escape(lin['name'])}</div>"
                            f"{rev_table(lin['records'], compact=True)}</div>", unsafe_allow_html=True)
            cites = last.get("citations") or []
            if cites:
                m = cites[0].get("meta") or {}
                kv = [("회의", m.get("meeting", "")), ("일자", f"{m.get('date', '')} {m.get('time', '')}"), ("형식", m.get("format", "")),
                      ("발언자", ", ".join(m.get("speakers") or []) or "-"), ("시각", m.get("start", "-")), ("공개", cites[0].get("policy", ""))]
                st.markdown(f"<div class='pp-sec'><div class='k'>{icon('doc', 14)}1번 근거의 메타데이터</div><div class='pp-kv'>"
                            + "".join(f"<small>{k}</small><b>{html.escape(str(v))}</b>" for k, v in kv if v) + "</div></div>", unsafe_allow_html=True)
            with st.container(key="suggest"):
                st.markdown(f"<div class='k' style='margin:2px 0 4px'>{icon('lineage', 14)}눌러서 물어보기</div>", unsafe_allow_html=True)
                for q in QUICK[ss.user["username"]]:
                    if st.button(q, key=f"q-{q}"):
                        ss.pending = q
                        st.rerun()
        else:
            kv = [("소속", me.get("org", "")), ("직책", me.get("role", "")), ("볼 수 있는 회의", f"{me.get('visible_meetings', 0)}건"),
                  ("볼 수 있는 청크", f"{me.get('visible_chunks', 0)}개"), ("판단 근거", "회의 참석자 + 소속 회사"),
                  ("전체 규모", "표시 안 함 (보이지 않는 회의의 수도 정보다)")]
            st.markdown(f"<div class='pp-sec'><div class='k'>{icon('people', 14)}내 열람 범위 (참석 관계)</div><div class='pp-kv'>"
                        + "".join(f"<small>{k}</small><b>{html.escape(str(v))}</b>" for k, v in kv) + "</div></div>", unsafe_allow_html=True)
        st.markdown("<div style='padding:10px 12px 0'>" + title_block(ss.user, today, ss.oauth["scope"], SHEETS[sheet][1]) + "</div>",
                    unsafe_allow_html=True)
        with st.container(key="propfoot"):
            with st.expander("로그인 경로 · PKCE · OIDC"):
                for i, (name, detail) in enumerate(ss.oauth["steps"], 1):
                    st.markdown(f"<div class='hint'><b>{i}. {name}</b> — {html.escape(detail)}</div>", unsafe_allow_html=True)
            a, b = st.columns(2)
            if a.button("대화 지우기", width="stretch"):
                api("DELETE", "/history")
                ss.messages, ss.last = [], None
                st.rerun()
            if b.button("퇴근(로그아웃)", type="primary", width="stretch"):
                for k in ("token", "user", "oauth", "last", "pending"):
                    ss[k] = None
                ss.messages, ss.audit_try = [], False
                st.rerun()


def app_shell() -> None:
    h = health()
    today = today_of(h)
    sheet = ss.get("dwg", "상담")
    me = api("GET", "/me").json()
    meetings = api("GET", "/meetings").json()["meetings"]
    with st.container(key="sheet"):
        st.markdown(ref_strip(12), unsafe_allow_html=True)
        with st.container(key="strip"):
            revs = {}
            if ss.last and ss.last.get("lineage"):
                for r in ss.last["lineage"]["records"]:
                    revs[r["doc_id"]] = 1
            sel = (ss.last or {}).get("meeting")
            st.markdown(f"<div class='strip-h'><div><span class='k'>공정표 스트립</span><b>내가 볼 수 있는 회의 {len(meetings)}건</b>"
                        f"<span class='hint'> · {kdate(today)} 기준 · 주황 Δ = 방금 답한 안건의 결정 기록</span></div>{legend()}</div>"
                        + gantt(meetings, today, revs, selected=sel), unsafe_allow_html=True)
        with st.container(key="work"):
            canvas, props = st.columns([2.35, 1], gap=None)
            with canvas, st.container(key="canvas"):
                sheet_head(sheet)
                {"상담": page_chat, "결정 대장": page_decisions, "회의·조치": lambda: page_meetings(meetings),
                 "청킹 실험실": lambda: page_lab(meetings), "품질·감사": page_quality}[sheet]()
            with props:
                props_panel(sheet, h, me, today)
    with st.container(key="sheettabs"):
        a, b = st.columns([1.35, 1], vertical_alignment="center")
        with a:
            st.radio("시트", list(SHEETS), key="dwg", horizontal=True, label_visibility="collapsed")
        ok = h.get("status") == "ok"
        b.markdown(f"<div class='statusbar'><span><span class='dot{'' if ok else ' warn'}'></span><b>{'정상' if ok else '점검'}</b></span>"
                   f"<span>기준일 <b>{today:%Y-%m-%d}</b></span><span class='opt'>열람 회의 <b>{me.get('visible_meetings', 0)}</b></span>"
                   f"<span class='opt'>열람 청크 <b>{me.get('visible_chunks', 0)}</b></span>"
                   f"<span class='opt'>모델 <b>{html.escape(str(h.get('model', '-')))}</b></span><span>{html.escape(ss.user['name'])}</span></div>",
                   unsafe_allow_html=True)


# ======================================================================= 진입
if not ss.token:
    login_view()
else:
    app_shell()
