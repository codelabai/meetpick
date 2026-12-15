"""pgvector 저장소(pgstore) 테스트. 실제 Postgres 없이 가짜 연결로 SQL·폴백·검색 통합을 확인한다.

진짜 Neon/로컬 Postgres 와의 왕복은 여기서 검증하지 않는다(클라우드 인스턴스 필요) —
검증하는 것은 ① 보내는 SQL 이 스키마·행을 올바르게 만드는가 ② pgvector 가 돌려주는 유사도로
검색 결과가 메모리 계산과 같게 나오는가 ③ 연결·쿼리 실패 때 메모리로 빠지는가 이다.
"""
from __future__ import annotations

import pytest

from app.ingest.index import KnowledgeIndex
from app.search import pgstore
from app.search.retriever import search


# ---------------------------------------------------------------- 가짜 psycopg 풀
def parse_vec(lit: str) -> list[float]:
    return [float(x) for x in lit.strip("[]").split(",")]


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class FakeConn:
    """INSERT 된 벡터를 기억해 두었다가 SELECT 에서 진짜 cosine(float64)을 계산해 돌려주는 가짜 연결."""

    def __init__(self):
        self.sql: list[str] = []
        self.inserted: list[tuple] = []
        self.fail_query = False

    def execute(self, sql, params=None):
        self.sql.append(sql.strip())
        if sql.strip().startswith("SELECT"):
            if self.fail_query:
                raise RuntimeError("connection dropped")
            qv, ids = parse_vec(params[0]), params[1]
            vecs = {r[0]: parse_vec(r[3]) for r in self.inserted}
            return FakeResult([(cid, sum(x * y for x, y in zip(qv, vecs[cid]))) for cid in ids if cid in vecs])
        return FakeResult([])

    def cursor(self):
        return FakeCursor(self)

    def transaction(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def executemany(self, sql, rows):
        self.conn.inserted.extend(rows)


class FakePool:
    def __init__(self):
        self.conn = FakeConn()
        self.closed = False

    def connection(self):
        return self.conn

    def close(self):
        self.closed = True


# ---------------------------------------------------------------- 단위
def test_vec_literal_format():
    assert pgstore._vec_literal([0.5, -0.25, 1.0]) == "[0.500000,-0.250000,1.000000]"


def test_connect_empty_is_none():
    assert pgstore.connect("") is None


def test_connect_unreachable_is_none_and_fast():
    # 127.0.0.1:1 은 즉시 거절된다 — 없는 DB 에서 기동이 멈추지 않는지(수 초 안에 None) 확인
    assert pgstore.connect("postgresql://nobody@127.0.0.1:1/nothing", connect_timeout=1) is None


def test_sync_writes_schema_and_rows(index):
    pool = FakePool()
    n = pgstore.sync(pool, index.chunks)
    assert n == len(index.chunks) == len(pool.conn.inserted)
    joined = " ".join(pool.conn.sql)
    assert "CREATE EXTENSION" in joined and "DROP TABLE" in joined and "CREATE TABLE" in joined
    row = pool.conn.inserted[0]
    assert row[0] == index.chunks[0].chunk_id and row[1] == index.chunks[0].doc_id
    assert len(parse_vec(row[3])) == 768   # 임베딩 차원 그대로


def test_attach_failure_leaves_memory_mode(index):
    assert pgstore.attach(index, "postgresql://nobody@127.0.0.1:1/nothing", connect_timeout=1) is False
    assert index.pg is None


def test_attach_empty_url_is_noop(index):
    assert pgstore.attach(index, "") is False and index.pg is None


def test_vector_scores_error_returns_none():
    pool = FakePool()
    pool.conn.fail_query = True
    assert pgstore.vector_scores(pool, [0.1] * 768, ["A#0"]) is None


# ---------------------------------------------------------------- 검색 통합: pgvector 다리가 메모리 계산과 같은 결과를 내는가
@pytest.fixture()
def pg_index():
    ix = KnowledgeIndex().build()
    pool = FakePool()
    pgstore.sync(pool, ix.chunks)
    ix.pg = pool
    return ix


def test_pgvector_search_matches_memory(index, pg_index, P):
    q = "3층 슬래브 타설 일정이 어떻게 바뀌었어?"
    mem = search(index, q, P["kim"], k=4)
    pg = search(pg_index, q, P["kim"], k=4)
    assert [h.chunk.chunk_id for h in pg["hits"]] == [h.chunk.chunk_id for h in mem["hits"]]
    assert pg["before_rerank"] == mem["before_rerank"]
    for h in pg["hits"]:
        assert h.vector_rank is not None   # 벡터 순위가 실제로 매겨졌다


def test_pg_query_failure_falls_back_to_memory(pg_index, P):
    q = "외벽 마감재 최종 결정은?"
    before = search(pg_index, q, P["hong"], k=4)
    pg_index.pg.conn.fail_query = True   # 쿼리 시점에 DB 가 끊긴 상황
    after = search(pg_index, q, P["hong"], k=4)
    assert [h.chunk.chunk_id for h in after["hits"]] == [h.chunk.chunk_id for h in before["hits"]]


def test_pool_recovers_after_server_drops_connections(index, tmp_path):
    """Neon 이 유휴 컴퓨트를 멈추며 연결을 끊어도 풀이 끊긴 연결을 새로 열어 pgvector 점수를 낸다(메모리로 내려가지 않는다).

    pgserver(내장 PostgreSQL)가 설치된 환경에서만 실제 서버로 검사한다."""
    import psycopg
    pgserver = pytest.importorskip("pgserver")
    srv = pgserver.get_server(tmp_path / "pg", cleanup_mode="stop")
    uri = srv.get_uri()
    pool = pgstore.connect(uri)
    try:
        assert pool is not None and pgstore.sync(pool, index.chunks) == len(index.chunks)
        ids = [c.chunk_id for c in index.chunks[:3]]
        with psycopg.connect(uri, autocommit=True) as c:
            c.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid <> pg_backend_pid() AND datname = current_database()")
        scores = pgstore.vector_scores(pool, index.chunks[0].vector, ids)
        assert scores is not None and set(scores) == set(ids)
    finally:
        pool.close()
