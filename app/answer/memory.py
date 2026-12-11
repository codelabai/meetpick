"""대화 상태와 TTL 캐시. (Day015 Redis — 대화 세션·TTL 캐시)

REDIS_URL 이 있고 연결되면 Redis 를, 아니면 같은 인터페이스의 메모리 구현을 쓴다.
- 대화 기록: 사용자별 최근 20턴, 마지막 대화 후 30분(session_ttl)이 지나면 만료
- 답변 캐시: (사용자, 질문) 이 같으면 10분(cache_ttl) 동안 검색·생성을 건너뛴다.
  사용자를 키에 넣는 이유: 회의록 권한은 '누가 그 회의에 있었나'로 갈리고, '내 조치'처럼 사람마다 답이 다르다.
"""
from __future__ import annotations

import hashlib
import json
import time

from ..config import settings
from ..domain import find_subjects, subject_name
from ..search.textutil import words

REFERENCE_WORDS = ("그거", "그건", "그것", "이거", "이건", "거기", "그럼", "그러면", "그때", "그 안건", "그 결정", "그 일정")
MAX_TURNS = 20


def _connect(url: str):
    if not url:
        return None
    try:
        import redis
        client = redis.Redis.from_url(url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)
        client.ping()  # 연결이 안 되면 메모리로 폴백 — URL 만 있고 Redis 가 죽어 있어도 멈추지 않는다
        return client
    except Exception:
        return None


class ConversationStore:
    def __init__(self, redis_url: str | None = None, ttl: int | None = None, clock=time.time):
        self._r = _connect(settings.redis_url if redis_url is None else redis_url)
        self._mem: dict[str, list[dict]] = {}
        self.ttl = ttl or settings.session_ttl_sec
        self.clock = clock

    @property
    def backend(self) -> str:
        return "redis" if self._r else "memory"

    def add(self, user: str, turn: dict) -> None:
        turn = {**turn, "ts": self.clock()}
        if self._r:
            key = f"meetpick:hist:{user}"
            self._r.rpush(key, json.dumps(turn, ensure_ascii=False))
            self._r.ltrim(key, -MAX_TURNS, -1)
            self._r.expire(key, self.ttl)
            return
        turns = [t for t in self._mem.get(user, []) if self.clock() - t["ts"] < self.ttl]
        self._mem[user] = (turns + [turn])[-MAX_TURNS:]

    def get(self, user: str) -> list[dict]:
        if self._r:
            return [json.loads(x) for x in self._r.lrange(f"meetpick:hist:{user}", 0, -1)]
        turns = self._mem.get(user, [])
        if turns and self.clock() - turns[-1]["ts"] >= self.ttl:  # 세션 만료
            self._mem.pop(user, None)
            return []
        return list(turns)

    def clear(self, user: str) -> None:
        if self._r:
            self._r.delete(f"meetpick:hist:{user}")
        self._mem.pop(user, None)

    def all_activity(self) -> list[dict]:
        """품질감사용: 사용자별 대화 활동 요약 (audit:read scope 가 있어야 호출된다)."""
        if self._r:
            data = {k.rsplit(":", 1)[-1]: [json.loads(x) for x in self._r.lrange(k, 0, -1)]
                    for k in self._r.scan_iter("meetpick:hist:*")}
        else:
            data = self._mem
        return [{"user": u, "turns": len(ts), "refused": sum(t.get("refused", False) for t in ts),
                 "recent_questions": [t["question"] for t in ts[-5:]], "last_active": max(t["ts"] for t in ts)}
                for u, ts in sorted(data.items()) if ts]


class AnswerCache:
    def __init__(self, redis_url: str | None = None, ttl: int | None = None, clock=time.time):
        self._r = _connect(settings.redis_url if redis_url is None else redis_url)
        self._mem: dict[str, tuple[float, dict]] = {}
        self.ttl = ttl or settings.cache_ttl_sec
        self.clock = clock
        self.hits = self.misses = 0

    @staticmethod
    def key(user: str, question: str) -> str:
        norm = " ".join(question.split()).lower()
        return "meetpick:ans:" + hashlib.sha256(f"{user}|{norm}".encode()).hexdigest()[:24]

    def get(self, user: str, question: str) -> dict | None:
        k = self.key(user, question)
        if self._r:
            raw = self._r.get(k)
            val = json.loads(raw) if raw else None
        else:
            item = self._mem.get(k)
            val = item[1] if item and self.clock() - item[0] < self.ttl else None
        self.hits += val is not None
        self.misses += val is None
        return val

    def put(self, user: str, question: str, value: dict) -> None:
        k = self.key(user, question)
        if self._r:
            self._r.setex(k, self.ttl, json.dumps(value, ensure_ascii=False))
        else:
            self._mem[k] = (self.clock(), value)

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {"hits": self.hits, "misses": self.misses, "hit_rate": round(self.hits / total, 3) if total else 0.0}


# 주제어 없이 이런 말로만 된 짧은 질문은 앞 대화의 후속 질문이다('왜 바뀌었어?', '언제로 정해졌어?', '누가 결정했어?')
FOLLOW_PREFIX = ("왜", "언제", "누가", "누구", "어디", "어떻게", "얼마", "몇", "무슨", "뭐", "다시", "바뀌", "바꿨", "변경", "번복", "최종",
                 "확정", "결정", "정해", "보류", "처음", "원래", "이전", "지금", "현재", "그", "이", "됐", "되", "했", "한", "할", "있", "없", "이유")
MEETING_REF = ("그 회의", "그 회의에서", "그날 회의", "같은 회의")


def rewrite_query(question: str, history: list[dict]) -> str:
    """회의 기록 대화는 안건을 이어 가며 묻는다. 앞 대화의 안건을 채워 질문을 완성한다.

    - '그거 왜 바뀌었어?'           → '3층 슬래브 타설 그거 왜 바뀌었어?'   (지시어)
    - '최종은 언제야?'              → '외벽 마감재 최종은 언제야?'         (짧은 생략형)
    - '그 회의에서 보류된 건?'       → '[M10] 그 회의에서 보류된 건?'       (회의 지시어 → 앞 답의 회의)
    질문에 자기 안건이 있으면 바꾸지 않는다.
    """
    if any(r in question for r in MEETING_REF):
        for turn in reversed(history):
            if turn.get("meeting"):
                return f"[{turn['meeting']}] {question}"
    if find_subjects(question):
        return question
    refs = tuple(r.replace(" ", "") for r in REFERENCE_WORDS)
    content = [w for w in words(question) if not w.startswith(FOLLOW_PREFIX) and not w.startswith(refs)]
    if content:
        return question
    for turn in reversed(history):
        prev = find_subjects(turn.get("rewritten") or turn.get("question", "")) or ([turn["subject"]] if turn.get("subject") else [])
        if prev:
            return f"{subject_name(prev[0])} {question}"
    return question


def context_subject(question: str) -> str | None:
    subs = find_subjects(question)
    return subs[0] if subs else None
