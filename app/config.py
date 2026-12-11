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
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL"))
    as_url: str = field(default_factory=lambda: _env("AS_URL", "http://127.0.0.1:8031"))      # 인가 서버
    resource_uri: str = field(default_factory=lambda: _env("RESOURCE_URI", "https://meetpick.local/api"))
    # 기준일. 화면·API 는 실제 오늘, 테스트·평가는 MEET_TODAY=2027-04-20 으로 고정한다.
    # 회의 데이터는 기준일 기준 상대 날짜라 '지난주 회의'가 언제 열어도 실제 회의를 가리킨다.
    today: dt.date = field(default_factory=_today)
    bucket_capacity: int = 10
    bucket_refill_per_sec: float = 0.5
    top_k: int = 4
    min_evidence: float = 0.30
    cache_ttl_sec: int = 600
    session_ttl_sec: int = 1800

    @property
    def data_dir(self) -> Path:
        """기준일이 고정값이면 커밋된 data/ 를, 아니면 기준일 데이터를 data/live/<기준일>/ 에 만들어 쓴다."""
        if self.today == PINNED:
            return ROOT / "data"
        live = ROOT / "data" / "live" / self.today.isoformat()
        if not (live / "manifest.json").exists():
            import importlib.util
            spec = importlib.util.spec_from_file_location("make_data", ROOT / "data" / "make_data.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.generate(self.today, live)
        return live


settings = Settings()
