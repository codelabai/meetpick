"""외부 LLM 오류·요청이 API 키를 드러내지 않는지 (2026-12-15 stockpick-rag 라이브 키 노출 사건의 재발 방지)."""
import httpx

from app.answer import llm
from app.answer.llm import RemoteLLM, is_not_found, redact, safe_error

FAKE_KEY = "AQ.Ab8FakeKeyForTests_1234567890abcdefXYZ"


def test_redact_and_safe_error():
    url = f"https://generativelanguage.googleapis.com/v1beta/models/x:generateContent?key={FAKE_KEY}"
    assert FAKE_KEY not in redact(f"url {url} Bearer sk-proj-abcdefghijklmnopqrstuvwxyz")
    req = httpx.Request("POST", url)
    e = httpx.HTTPStatusError(f"Client error '404' for url '{url}'", request=req,
                              response=httpx.Response(404, request=req, json={"error": {"message": "no longer available"}}))
    msg = safe_error(e)
    assert FAKE_KEY not in msg and "googleapis" not in msg and msg.startswith("HTTP 404")
    assert safe_error(httpx.ReadTimeout("timed out")) == "응답 시간 초과"


def test_gemini_key_in_header_and_current_model(monkeypatch):
    seen = {}

    def fake_post(url, **kw):
        seen.update(url=url, params=kw.get("params"), headers=kw.get("headers") or {})
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"candidates": [{"content": {"parts": [{"text": "- 답 [1]"}]}}]})

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    m = RemoteLLM("gemini", FAKE_KEY)
    m.answer("질문", ["출처"])
    assert FAKE_KEY not in seen["url"] and not seen["params"] and seen["headers"].get("x-goog-api-key") == FAKE_KEY
    assert "gemini-2.5" not in m.name and m.name in seen["url"]


def test_bulleted_not_found():
    assert is_not_found("- 자료에서 확인되지 않습니다.") and is_not_found(llm.NOT_FOUND) and not is_not_found("- 답 [1]")
