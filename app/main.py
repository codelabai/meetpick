"""FastAPI 리소스 서버. (Day006 구조, Day007 DI·Pydantic, Day008 SSE·WebSocket, Day010 제한·로그, Day011 PRM, Day016 step-up)

토큰 발급은 인가 서버(app.security.aserver, :8031)가 하고, 이 서버는 공개키로 검증만 한다.
실행: uvicorn app.main:app --port 8030   (인가 서버: uvicorn app.security.aserver:app --port 8031)

scope 와 엔드포인트
  kb:read     회의 기록 검색·답변·회의 타임라인·결정 대장·조치 대장·청킹 비교  (무엇이 보이는지는 참석 관계가 정한다)
  audit:read  회의록 열람 감사(누가 무엇을 물었나)                              (원청 현장소장 — 필요할 때 step-up)
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .answer.service import RagService
from .answer.tools import actions as list_actions
from .config import ROOT, settings
from .domain import SUBJECTS, parse_filter, subject_name
from .ingest.index import STRATEGIES, KnowledgeIndex
from .search import pgstore
from .search.retriever import search
from .security import authlog
from .security.aserver import USERS, principal
from .security.ratelimit import TokenBucket
from .security.tokens import TokenError, User, verify

log = logging.getLogger("meetpick")
logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


class State:
    service: RagService | None = None
    index_ms: float = 0.0
    variants: dict = {}   # 청킹 전략별 색인(청킹 실험실 미리보기용, 처음 요청 때 만든다)


state = State()
bucket = TokenBucket(settings.bucket_capacity, settings.bucket_refill_per_sec)


@asynccontextmanager
async def lifespan(app: FastAPI):
    t = time.perf_counter()
    index = await KnowledgeIndex().build_async()
    await asyncio.to_thread(pgstore.attach, index, settings.database_url)   # DATABASE_URL 이 없거나 실패하면 메모리 모드
    state.service = RagService(index)
    state.variants = {"agenda": index}
    state.index_ms = round((time.perf_counter() - t) * 1000)
    log.info(json.dumps({"event": "index_ready", "chunks": len(index.chunks), "ms": state.index_ms}))
    yield


app = FastAPI(title="meetpick API", version="1.0.0", lifespan=lifespan,
              description="한결건설 현장 회의록 결정사항 챗봇 API (교육용 가상 데이터)")


@app.middleware("http")
async def access_log(request: Request, call_next):
    """JSON 구조화 로그 + 요청 ID (Day010). 질문 본문·토큰은 로그에 남기지 않는다."""
    rid = request.headers.get("x-request-id", uuid.uuid4().hex[:12])
    t = time.perf_counter()
    response = await call_next(request)
    response.headers["x-request-id"] = rid
    log.info(json.dumps({"event": "http", "rid": rid, "method": request.method, "path": request.url.path,
                         "status": response.status_code, "ms": round((time.perf_counter() - t) * 1000, 1)}))
    return response


# ---------------------------------------------------------------- 인가
PRM_PATH = "/.well-known/oauth-protected-resource"
SCOPES = ["kb:read", "audit:read"]


def oauth_challenge(e: TokenError, prm_url: str) -> HTTPException:
    """401 invalid_token / 403 insufficient_scope 를 WWW-Authenticate 챌린지로 (Day011, Day016)."""
    parts = [f'resource_metadata="{prm_url}"', f'error="{e.error}"']
    if e.status == 403 and e.scope:
        parts.append(f'scope="{e.scope}"')
    return HTTPException(e.status, {"error": e.error, "error_description": e.desc, "scope": e.scope or None},
                         headers={"WWW-Authenticate": "Bearer " + ", ".join(parts)})


bearer = HTTPBearer(auto_error=False)


def require(*scopes: str):
    def dep(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
        prm_url = str(request.base_url).rstrip("/") + PRM_PATH
        if cred is None:
            raise oauth_challenge(TokenError("invalid_token", "Bearer 토큰이 필요합니다"), prm_url)
        try:
            return verify(cred.credentials, set(scopes))
        except TokenError as e:
            raise oauth_challenge(e, prm_url) from e
    return dep


def limited(user: User = Depends(require("kb:read"))) -> User:
    """사용자별 토큰 버킷. 비면 429 와 Retry-After."""
    if not bucket.allow(user.username):
        wait = max(1, round(bucket.retry_after(user.username)))
        raise HTTPException(429, "요청이 너무 많습니다. 잠시 후 다시 시도하세요", headers={"Retry-After": str(wait)})
    return user


def svc() -> RagService:
    if state.service is None:
        raise HTTPException(503, "색인을 준비 중입니다")
    return state.service


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=500, examples=["3층 슬래브 타설 언제야?"])


# ---------------------------------------------------------------- 공개
def _build_sig() -> str:
    try:
        from .buildsig import code_hash
        return code_hash()
    except Exception:
        return ""


@app.get("/health")
def health():
    s = state.service
    ix = s.index if s else None
    return {"status": "ok" if s else "starting", "chunks": len(ix.chunks) if ix else 0, "docs": len(ix.docs) if ix else 0,
            "records": len(ix.records) if ix else 0, "model": s.llm.name if s else None,  # 공개 헬스 체크: 색인 규모만(내용·목록 없음)
            "memory": s.store.backend if s else None, "vector": "pgvector" if ix is not None and ix.pg else "memory",
            "embedder": ix.embedder.name if ix else None,
            "strategy": ix.strategy if ix else None, "index_ms": state.index_ms, "build": _build_sig(),
            "today": settings.today.isoformat(), "anchor": ix.anchor if ix else None}


@app.get(PRM_PATH)
def protected_resource_metadata():
    """RFC 9728 PRM (Day011). 토큰 없이 읽을 수 있는 유일한 문서 — 클라이언트는 여기서 인가 서버를 찾는다."""
    return {"resource": settings.resource_uri, "authorization_servers": [settings.as_url],
            "scopes_supported": SCOPES, "bearer_methods_supported": ["header"],
            "resource_name": "한결건설 현장 회의 기록 API"}


# ---------------------------------------------------------------- kb:read
@app.get("/me")
def me(user: User = Depends(require("kb:read")), s: RagService = Depends(svc)):
    ix = s.index
    return {"username": user.username, "name": user.name, "org": user.org, "role": user.role, "is_prime": user.is_prime,
            "scope": sorted(user.scope), "rate_remaining": bucket.remaining(user.username), "cache": s.cache.stats(),
            # 전체 회의·청크 수는 주지 않는다 — '보이지 않는 회의가 몇 개 있다'는 것도 참석하지 않은 사람에게는 정보다
            "visible_meetings": len(ix.meetings(user)), "visible_chunks": sum(c.visible_to(user) for c in ix.chunks)}


@app.get("/meetings")
def meetings(user: User = Depends(require("kb:read")), s: RagService = Depends(svc)):
    """회의 타임라인: 보이는 회의·메일만 날짜순. 보이지 않는 회의는 열렸다는 사실도 알려 주지 않는다."""
    ix, out = s.index, []
    for d in ix.meetings(user):
        recs = [r for r in ix.records if r.doc_id == d.doc_id and r.access.ok(user)]
        out.append({**d.public(), "decisions": sum(r.kind == "결정" for r in recs), "holds": sum(r.kind == "보류" for r in recs),
                    "subjects": sorted({subject_name(r.subject) for r in recs}),
                    "hidden_chunks": d.chunks - sum(c.visible_to(user) for c in ix.chunks if c.doc_id == d.doc_id)})
    return {"today": settings.today.isoformat(), "meetings": out}


@app.get("/decisions")
def decisions(user: User = Depends(require("kb:read")), s: RagService = Depends(svc)):
    """결정 대장: 안건마다 결정 이력(REV)과 지금 상태. 보이는 기록만으로 잇는다."""
    out = []
    for sid in SUBJECTS:
        lin = s.index.lineage(sid, user)
        if lin:
            out.append({"subject": sid, "name": subject_name(sid), "current": lin[-1], "records": lin,
                        "changes": sum(r["status"] == "대체됨" for r in lin)})
    out.sort(key=lambda x: x["current"]["date"], reverse=True)
    return {"subjects": out}


@app.get("/actions")
def actions_api(user: User = Depends(require("kb:read")), s: RagService = Depends(svc)):
    rows = list_actions(s.index, user)
    return {"today": settings.today.isoformat(), "actions": rows, "mine": [r for r in rows if r["owner"] == user.name]}


@app.get("/documents")
def documents(user: User = Depends(require("kb:read")), s: RagService = Depends(svc)):
    """보이는 문서만. 메타데이터 출처(매니페스트·VTT NOTE·DOCX 머리 표·메일 헤더)와 마스킹 건수를 함께 준다."""
    out = []
    for d in s.index.visible_docs(user):
        visible = [c for c in s.index.chunks if c.doc_id == d.doc_id and c.visible_to(user)]
        out.append({**d.public(), "visible_chunks": len(visible), "hidden_sections": d.chunks - len(visible)})
    return {"visible": len(out), "documents": sorted(out, key=lambda x: (x["date"], x["time"]))}


@app.get("/glossary")
def glossary(user: User = Depends(require("kb:read")), s: RagService = Depends(svc)):
    rows = []
    for c in s.index.chunks:
        if c.doc_id == "GLOSSARY" and c.visible_to(user):
            cells = c.meta.get("cells", {})
            rows.append({"term": cells.get("용어", ""), "meaning": cells.get("뜻", ""), "example": cells.get("예문", "")})
    return {"terms": rows}


@app.get("/chunking/{doc_id}")
def chunking_preview(doc_id: str, user: User = Depends(require("kb:read")), s: RagService = Depends(svc)):
    """청킹 실험실: 같은 문서를 전략 6종으로 자른 결과. 내가 볼 수 있는 문서·구역만 보여 준다."""
    d = s.index.docs.get(doc_id)
    if not d or not d.visible_to(user):
        raise HTTPException(404, "열람할 수 없는 문서입니다")
    out = {}
    for name in STRATEGIES:
        if name not in state.variants:
            state.variants[name] = KnowledgeIndex(strategy=name).build()
        cs = [c for c in state.variants[name].chunks if c.doc_id == doc_id and c.visible_to(user)]
        out[name] = [{"chunk_id": c.chunk_id, "heading": c.heading, "text": c.text, "len": len(c.text),
                      "header": c.search_text[: c.search_text.find("]") + 1] if c.search_text.startswith("[") else "",
                      "parent": c.meta.get("parent")} for c in cs]
    return {"doc": d.public(), "strategies": out}


@app.post("/filter")
def filter_preview(body: AskIn, user: User = Depends(require("kb:read")), s: RagService = Depends(svc)):
    """자기질의 미리보기: 질문 → 메타데이터 필터(JSON)."""
    return parse_filter(body.question, s.index.people).to_dict()


@app.post("/search")
def search_api(body: AskIn, user: User = Depends(limited), s: RagService = Depends(svc)):
    f = parse_filter(body.question, s.index.people)
    r = search(s.index, body.question, user, k=settings.top_k, meta_filter=f)
    return {"filter": f.to_dict(), "allowed_chunks": r["allowed"], "scoped_chunks": r["scoped"],
            "before_rerank": r["before_rerank"], "results": [h.to_dict() for h in r["candidates"]]}


@app.post("/chat")
def chat(body: AskIn, user: User = Depends(limited), s: RagService = Depends(svc)):
    return s.ask(body.question, user)


def _events(result: dict):
    meta = {k: v for k, v in result.items() if k != "answer"}
    yield "meta", meta
    text = result["answer"]
    for i in range(0, len(text), 4):
        yield "token", text[i:i + 4]
    yield "done", {}


@app.post("/chat/stream")
async def chat_stream(body: AskIn, user: User = Depends(limited), s: RagService = Depends(svc)):
    """SSE (Day008): meta → token × N → done. 인용 검증을 마친 답변만 흘려보낸다(검증 후 스트리밍)."""
    result = await asyncio.to_thread(s.ask, body.question, user)

    async def gen():
        for ev, data in _events(result):
            yield f"event: {ev}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
            if ev == "token":
                await asyncio.sleep(0.01)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.websocket("/ws/chat")
async def ws_chat(ws: WebSocket):
    """WebSocket 채팅 (Day008). 브라우저 WebSocket 은 헤더를 못 붙이므로 첫 메시지로 토큰을 보낸다."""
    await ws.accept()
    try:
        first = await ws.receive_json()
        user = verify(first.get("token", ""), {"kb:read"})
    except TokenError as e:
        await ws.send_json({"event": "error", "data": {"error": e.error, "error_description": e.desc}})
        await ws.close(code=4401)
        return
    msg = first
    try:
        while True:
            q = (msg.get("question") or "").strip()
            if len(q) >= 2:
                if not bucket.allow(user.username):
                    await ws.send_json({"event": "error", "data": {"error": "rate_limited"}})
                else:
                    result = await asyncio.to_thread(svc().ask, q, user)
                    for ev, data in _events(result):
                        await ws.send_json({"event": ev, "data": data})
            msg = await ws.receive_json()
    except WebSocketDisconnect:
        return


# ---------------------------------------------------------------- audit:read (step-up)
@app.get("/audit")
def audit(user: User = Depends(require("audit:read")), s: RagService = Depends(svc)):
    """원청 현장소장 전용 (Day016). audit:read 없는 토큰은 403 insufficient_scope + 필요 scope 힌트를 받는다.
    화면은 그 힌트로 인가 서버에 더 넓은 scope 를 다시 요청(step-up)한 뒤 재시도한다."""
    ix = s.index
    reach = [{"user": u, "name": rec["name"], "org": rec["org"], "role": rec["role"],
              "meetings": len(ix.meetings(principal(u))), "chunks": sum(c.visible_to(principal(u)) for c in ix.chunks)}
             for u, rec in USERS.items()]
    return {"auditor": user.username, "reach": reach, "activity": s.store.all_activity(), "cache": s.cache.stats(),
            "auth": authlog.recent()}  # 로그인·권한 상승 기록(인가 서버가 남긴 파일)


@app.get("/history")
def history(user: User = Depends(require("kb:read")), s: RagService = Depends(svc)):
    return {"turns": s.store.get(user.username)}


@app.delete("/history")
def clear_history(user: User = Depends(require("kb:read")), s: RagService = Depends(svc)):
    s.store.clear(user.username)
    return {"cleared": True}


@app.get("/eval/report")
def eval_report(user: User = Depends(require("kb:read"))):
    p = ROOT / "eval" / "report.json"
    if not p.exists():
        raise HTTPException(404, "평가 리포트가 없습니다. python -m eval.run_eval 을 먼저 실행하세요")
    return json.loads(p.read_text(encoding="utf-8"))
