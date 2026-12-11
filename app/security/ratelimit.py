"""토큰 버킷 요청 제한. (Day010 Rate Limiting, Day005 OWASP LLM10 무제한 소비)

사용자마다 양동이(capacity)에 토큰이 차 있고, 요청 1회에 1개를 쓴다. 토큰은 초당 refill 개씩 다시 찬다.
고정 창(1분 30회)과 달리 순간적인 몰림은 capacity 만큼 허용하면서 장기 평균 속도를 제한한다.
clock 을 주입할 수 있어 테스트에서 시간을 직접 움직일 수 있다.
"""
from __future__ import annotations

import time
from typing import Callable


class TokenBucket:
    def __init__(self, capacity: int, refill_per_sec: float, clock: Callable[[], float] = time.monotonic):
        self.capacity, self.refill, self.clock = capacity, refill_per_sec, clock
        self.state: dict[str, tuple[float, float]] = {}  # key → (남은 토큰, 마지막 갱신 시각)

    def _level(self, key: str) -> float:
        tokens, last = self.state.get(key, (float(self.capacity), self.clock()))
        return min(self.capacity, tokens + (self.clock() - last) * self.refill)

    def allow(self, key: str, cost: float = 1.0) -> bool:
        level = self._level(key)
        ok = level >= cost
        self.state[key] = (level - cost if ok else level, self.clock())
        return ok

    def retry_after(self, key: str, cost: float = 1.0) -> float:
        return max(0.0, (cost - self._level(key)) / self.refill)

    def remaining(self, key: str) -> int:
        return int(self._level(key))

    def reset(self) -> None:
        self.state.clear()
