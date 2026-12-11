"""코드 해시 — 기동 중인 서버가 현재 코드와 같은 버전인지 판별한다.

Streamlit Cloud 에서는 화면 프로세스가 재시작돼도 자식(uvicorn)이 살아남을 수 있다.
재배포로 코드가 바뀌었는데 옛 서버를 그대로 쓰면 화면과 API 버전이 섞인다.
/health 가 알려 주는 코드 해시와 화면 쪽이 계산한 해시가 같을 때만 그 서버를 쓴다.
"""
import hashlib
from pathlib import Path


def code_hash(root: Path | None = None) -> str:
    root = root or Path(__file__).resolve().parent.parent
    h = hashlib.sha256()
    for f in sorted((root / "app").rglob("*.py")):
        h.update(f.relative_to(root).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]
