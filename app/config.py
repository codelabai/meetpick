"""환경 설정. (Day006 프로젝트 구조, Day007 설정 주입)

값이 없으면 모두 모의(mock)·메모리 모드로 동작한다. 키·URL 을 넣으면 실제 서비스로 바뀐다.
"""
from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
PINNED = dt.date(2027, 4, 20)   # data/raw 를 만든 기준일 (테스트·평가 고정값)


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


def _today() -> dt.date:
    v = _env("MEET_TODAY")
    return dt.date.fromisoformat(v) if v else dt.date.today()


@dataclass(frozen=True)
class Settings:
    gemini_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    openai_key: str = field(default_factory=lambda: _env("OPENAI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    openai_model: str = field(default_factory=lambda: _env("OPENAI_MODEL", "gpt-4o-mini"))
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL"))
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL"))   # PostgreSQL+pgvector (비우면 메모리)
    as_url: str = field(default_factory=lambda: _env("AS_URL", "http://127.0.0.1:8031"))      # 인가 서버
    resource_uri: str = field(default_factory=lambda: _env("RESOURCE_URI", "https://meetpick.local/api"))
    # 기준일. 화면·API 는 실제 오늘, 테스트·평가는 MEET_TODAY=2027-04-20 으로 고정한다.
    # 회의 데이터는 기준일 기준 상대 날짜라 '지난주 회의'가 언제 열어도 실제 회의를 가리킨다.
    today: dt.date = field(default_factory=_today)
    # 로그인 보호(Day010 제한 · Day016 step-up) — 연속 실패가 이만큼이면 그 아이디를 잠근다. 시연 비밀번호는 환경 변수로 바꾼다.
    login_max_fails: int = field(default_factory=lambda: int(_env("LOGIN_MAX_FAILS", "5")))
    login_lock_sec: int = field(default_factory=lambda: int(_env("LOGIN_LOCK_SEC", "300")))
    demo_password: str = field(default_factory=lambda: _env("DEMO_PASSWORD", "demo1234"))
    state_dir: Path = field(default_factory=lambda: Path(_env("STATE_DIR") or ROOT / "data" / "state"))  # 로그인 감사 기록(git 무시)
    bucket_capacity: int = 10
    bucket_refill_per_sec: float = 0.5
    top_k: int = 4
    min_evidence: float = 0.30
    cache_ttl_sec: int = 600
    session_ttl_sec: int = 1800

    @property
    def data_dir(self) -> Path:
        """기준일이 고정값이면 커밋된 data/ 를, 아니면 기준일 데이터를 data/live/<기준일>/ 에 만들어 쓴다.

        캐시는 생성기 버전(DATA_VERSION)이 맞을 때만 재사용한다 — 라이브는 재배포해도 git 미추적 파일이
        남는 환경이라, 생성 로직을 고치고 버전을 올리지 않으면 옛 데이터가 계속 서빙된다.
        """
        global _LIVE_DATA_READY
        if self.today == PINNED:
            return ROOT / "data"
        live = ROOT / "data" / "live" / self.today.isoformat()
        if not _LIVE_DATA_READY:
            import importlib.util
            import json
            spec = importlib.util.spec_from_file_location("make_data", ROOT / "data" / "make_data.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            stamp = live / "manifest.json"
            try:
                current = json.loads(stamp.read_text(encoding="utf-8")).get("data_version")
            except (OSError, ValueError):
                current = None
            if current != mod.DATA_VERSION:
                mod.generate(self.today, live)
            _LIVE_DATA_READY = True
        return live


_LIVE_DATA_READY = False   # 프로세스당 한 번만 live 캐시 버전을 검사한다(버전은 재배포로만 바뀐다)

settings = Settings()
