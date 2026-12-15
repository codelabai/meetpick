"""PostgreSQL + pgvector 벡터 저장소. (Day014 PostgreSQL + pgvector)

DATABASE_URL 이 있고 연결되면 청크 벡터를 Postgres 에 저장하고 벡터 유사도를 pgvector 의 cosine 거리(<=>)로 계산한다.
없거나 연결·동기화에 실패하면 파이썬(메모리) 계산으로 자동 대체한다 — 결과 구조는 같고 모의 모드가 기본이다.

권한·메타데이터 필터는 애플리케이션에 그대로 둔다.
  pgvector 가 먼저 순위를 매기고 권한을 나중에 거르면 점수·개수로 보이지 않는 회의의 정보가 샌다(Day033).
  그래서 참석 관계로 후보를 먼저 가린 뒤, 살아남은 청크들의 유사도만 pgvector 에 묻는다.
  (BM25 는 pgvector 의 역할이 아니라서 파이썬에 남는다 — 벡터 다리만 Postgres 로 간다)

테이블은 기동 때마다 지우고 다시 만든다(DROP + CREATE).
  회의 기록은 읽기 전용 참조 데이터라 색인을 다시 만들 때 통째로 싱크하는 게 가장 단순하고,
  임베딩 차원을 바꿔도 스키마가 따라온다. meetpick 전용 이름이라 다른 테이블을 건드리지 않는다.
"""
from __future__ import annotations

import json
import logging

log = logging.getLogger("meetpick")

TABLE = "meetpick_chunks"


def _vec_literal(vec: list[float]) -> str:
    """pgvector 의 텍스트 입력 형식 '[0.1,0.2,...]'. pgvector-python 없이 문자열 캐스트(%s::vector)로 넣는다."""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def connect(url: str, connect_timeout: int = 8):
    """연결되면 ConnectionPool, 아니면 None.

    풀의 open(wait) 는 못 붙어도 계속 재시도하며 기다리는 구조라 기동이 수십 초 멈춘다.
    그래서 단발 연결(probe)로 먼저 확인한다 — 거절은 즉시, 응답 없는 주소는 connect_timeout 만큼만 기다린다.
    (Neon 무료 인스턴스는 잠들었다가 연결 때 깨어나느라 첫 연결이 몇 초 걸릴 수 있어 8초를 준다)
    probe 를 통과하면 풀은 백그라운드에서 연결을 채우고, 일시 끊김은 쿼리 때 vector_scores 가 받아서 메모리로 돌린다.
    """
    if not url:
        return None
    try:
        import psycopg
        from psycopg_pool import ConnectionPool
        psycopg.connect(url, connect_timeout=connect_timeout).close()
        # check: 꺼낼 때마다 연결을 검사해 끊긴 것(Neon 유휴 정지)은 새로 연다 — 없으면 끊긴 연결을 받은 질문이 메모리로 내려간다
        return ConnectionPool(url, min_size=1, max_size=4, timeout=5, open=True, check=ConnectionPool.check_connection,
                              kwargs={"connect_timeout": connect_timeout, "autocommit": True})
    except Exception as e:   # psycopg 미설치·주소 오타·DB 다운 모두 메모리 모드로 — 서버가 멈추면 안 된다
        log.warning(json.dumps({"event": "pg_unavailable", "error": type(e).__name__}))
        return None


def sync(pool, chunks: list) -> int:
    """색인의 벡터를 통째로 Postgres 에 싱크한다. 반환값은 넣은 행 수."""
    with pool.connection() as conn:
        with conn.transaction():
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            conn.execute(f"DROP TABLE IF EXISTS {TABLE}")
            conn.execute(f"CREATE TABLE {TABLE} (chunk_id text PRIMARY KEY, doc_id text, kind text, "
                         f"embedding vector({len(chunks[0].vector)}))")
            with conn.cursor() as cur:
                cur.executemany(
                    f"INSERT INTO {TABLE} (chunk_id, doc_id, kind, embedding) VALUES (%s, %s, %s, %s::vector)",
                    [(c.chunk_id, c.doc_id, c.kind, _vec_literal(c.vector)) for c in chunks])
    return len(chunks)


def attach(index, url: str | None, **kw) -> bool:
    """색인에 pgvector 저장소를 붙인다. 연결·싱크 어느 쪽이든 실패하면 붙이지 않고 False(메모리 모드)."""
    pool = connect(url or "", **kw)
    if pool is None:
        return False
    try:
        n = sync(pool, index.chunks)
    except Exception as e:
        log.warning(json.dumps({"event": "pg_sync_failed", "error": type(e).__name__}))
        pool.close()
        return False
    index.pg = pool
    log.info(json.dumps({"event": "pg_ready", "rows": n}))
    return True


def vector_scores(pool, qv: list[float], chunk_ids: list[str]) -> dict[str, float] | None:
    """후보 청크들의 cosine 유사도(1 - cosine 거리). 오류가 나면 None — 그 질문만 메모리 계산으로 대체한다.

    Neon 무료 인스턴스는 쉬는 동안 멈췄다가 연결 때 깨어나는데, 어쩌다 한 번 끊겨도 검색이 죽지 않게 한다.
    """
    if not chunk_ids:
        return {}
    try:
        with pool.connection() as conn:
            rows = conn.execute(
                f"SELECT chunk_id, 1 - (embedding <=> %s::vector) AS sim FROM {TABLE} WHERE chunk_id = ANY(%s)",
                (_vec_literal(qv), chunk_ids)).fetchall()
        return {r[0]: float(r[1]) for r in rows}
    except Exception as e:
        log.warning(json.dumps({"event": "pg_query_failed", "error": type(e).__name__}))
        return None
