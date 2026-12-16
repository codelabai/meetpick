"""로그인 감사 기록. (Day016 step-up · Day087 접근 기록)

인가 서버가 로그인 성공·실패·잠금·권한 상승을 남기고, 리소스 서버의 감사 API 가 읽는다.
두 서버는 프로세스가 달라 파일(state_dir/auth_audit.jsonl)로 나눈다. 비밀번호·토큰은 남기지 않는다.
운영에서는 중앙 로그 저장소에 변조 방지·보관 기간을 두고 남긴다.
"""
from __future__ import annotations

import json
import time

from ..config import settings


def _path():
    return settings.state_dir / "auth_audit.jsonl"


def record(event: str, username: str, **extra) -> None:
    rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, "user": username, **extra}
    try:
        _path().parent.mkdir(parents=True, exist_ok=True)
        with _path().open("a", encoding="utf-8") as f:
            print(json.dumps(rec, ensure_ascii=False), file=f)
    except OSError:
        pass


def recent(limit: int = 100) -> list[dict]:
    if not _path().exists():
        return []
    rows = [json.loads(x) for x in _path().read_text(encoding="utf-8").splitlines() if x.strip()]
    return rows[-limit:][::-1]
