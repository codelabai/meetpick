"""meetpick 화면 — 부팅 · 라우터. (Day020 Streamlit 채팅 UI, Day021 백엔드 통합)

실행: streamlit run ui/app.py
API(:8030)·인가 서버(:8031)가 떠 있지 않으면 boot_api() 가 두 서버를 자식 프로세스로 띄운다(Streamlit Cloud 대응).

화면 구성 — '현장 사무소 결정 보드'
  mp_client  세션 · API · OAuth 2.1 + PKCE + OIDC · 이동(go)        mp_kit    디자인 자산 · 배지 · 공정표 스트립 · 개정 이력표 · 표제란
  mp_shell   상단바 · 페이지 머리 · 상태 표시줄 · 푸터               mp_public 랜딩 · 현장 출입(로그인)
  mp_work    상담(+속성 패널) · 결정 대장 · 회의·조치 · 청킹 실험실 · 품질·감사
디자인: Tailwind 유틸리티(ui/tailwind.css, `npm run build:css` 로 생성) + theme.css(위젯·테마 장식) · Pretendard(눈누) · 구글 폰트 · Font Awesome · Unsplash.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
UI = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.append(str(UI))  # mp_* 모듈용. 뒤에 붙여야 ui/app.py 가 app 패키지를 가리지 않는다

st.set_page_config(page_title="meetpick · 현장 회의록 결정사항", page_icon=str(UI / "assets" / "favicon.png"), layout="wide",
                   initial_sidebar_state="collapsed")

from mp_client import API, AS_URL, PAGES, health, init_session, ss, today_of  # noqa: E402
from app.buildsig import code_hash  # noqa: E402
from mp_kit import load_assets  # noqa: E402
from mp_public import landing, login  # noqa: E402
from mp_shell import topbar  # noqa: E402
from mp_work import work  # noqa: E402


@st.cache_resource
def boot_api(mine: str) -> str:
    """API·인가 서버가 없으면 uvicorn 자식 프로세스로 띄운다. 코드 해시(mine)가 바뀔 때만 다시 실행된다.

    - 이미 떠 있는 서버는 /health 의 코드 해시가 지금 코드와 같을 때만 쓴다(재배포 후 남은 옛 서버 배제)
    - Streamlit Cloud 의 Secrets 는 환경변수가 아니라 st.secrets 로만 들어오므로 자식 프로세스 환경으로 복사한다
    - 코드 해시(mine)를 캐시 키로 받는다 — Streamlit Cloud 는 푸시를 받으면 프로세스를 재시작하지 않고 화면만 다시 그려서, 인자 없이 캐시하면 app/ 이 바뀌어도 옛 API 가 계속 돈다
    """
    import signal
    import subprocess
    import time
    from urllib.parse import urlparse


    url = urlparse(API)
    if url.hostname not in ("localhost", "127.0.0.1") or os.getenv("MEET_NO_SPAWN"):
        return "external"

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
        for key, val in st.secrets.items():
            if key not in env and isinstance(val, (str, int, float, bool)) and str(val):
                env[key] = str(val)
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


BOOT = boot_api(code_hash(ROOT))
init_session()
load_assets()

if ss.token and ss.page not in PAGES:
    ss.page = "chat"
elif not ss.token and ss.page in PAGES:
    ss.page = "landing"
topbar()
if not ss.token and ss.page == "login":
    login()
elif not ss.token:
    landing()
else:
    h = health()
    work(ss.page, h, today_of(h))
