"""LLM 계층. (Day003 LLM API·tool use, Day023 프롬프트 엔지니어링 CoT·Few-shot·ReAct)

- MockLLM: API 키 없이 동작. 검색된 출처에서 질문과 가장 겹치는 문장을 골라 인용과 함께 엮는다(추출형 요약).
  결과가 항상 같아서 테스트·평가·시연이 흔들리지 않는다.
- RemoteLLM: .env 에 OPENAI_API_KEY(우선) 또는 GEMINI_API_KEY 가 있으면 실제 모델을 호출한다.
  어떤 모델이든 답변은 policy.verify_citations 를 통과해야 하며, 실패하면 MockLLM 답변으로 대체한다.
"""
from __future__ import annotations

import re

import httpx

from ..config import settings
from ..ingest.chunking import split_sentences
from ..search.textutil import bigrams, words

NOT_FOUND = "자료에서 확인되지 않습니다."
SPEAKER_RE = re.compile(r"^([가-힣]{2,4}):\s+")

SYSTEM_PROMPT = """너는 한결건설 '판교 세움바이오 R&D센터 신축공사' 현장의 회의 기록 도우미 '미트픽'이다.
규칙:
1. 아래 [출처]에 있는 회의 기록만 사용한다. 출처에 없는 내용은 추측하지 말고 "자료에서 확인되지 않습니다"라고 쓴다.
2. 사실 문장은 '- ' 글머리표로 쓰고, 문장 끝에 근거 출처 번호를 [1] 처럼 붙인다. 누가 말했는지 알 수 있으면 화자를 앞에 쓴다.
3. 같은 안건의 결정이 여러 개면 날짜가 가장 늦은 것이 유효하다. 이전 결정을 현재 결정처럼 쓰지 않는다.
4. 발언으로 사람을 평가하지 않고, 회의록 내용을 바꿔 쓰지 않는다. 날짜·수치는 출처 그대로 쓴다."""

# Few-shot 예시 (Day023): 형식(화자 + 글머리표 + 출처 번호)을 한 번 보여 준다.
# 예시는 골든셋과 겹치지 않는 주제로 둔다 — 평가 질문이 예시에 섞이면 점수가 부풀려진다(Day039 유출 검사가 잡아냄).
FEW_SHOT = """[예시 출처]
[1] 제9차 주간 공정회의 > 00:02:10 · 현장 식당: 정다운: 현장 식당 점심 배식은 11시 30분에 시작합니다.
[예시 질문] 현장 식당 점심은 몇 시부터야?
[예시 답변]
- 정다운: 현장 식당 점심 배식은 11시 30분에 시작합니다 [1]
"""

# CoT 지시 (Day023): 생각 과정은 내부에서만 하고, 최종 답변에는 근거 문장만 남기게 한다.
COT_HINT = "먼저 질문에 필요한 사실을 출처에서 찾고(생각은 출력하지 않는다), 찾은 사실만 글머리표로 답한다."


def build_prompt(question: str, sources: list[str]) -> str:
    ctx = "\n".join(f"[{i}] {s}" for i, s in enumerate(sources, 1))
    return f"{FEW_SHOT}\n{COT_HINT}\n\n[출처]\n{ctx}\n\n[질문]\n{question}\n\n[답변]"


ENDINGS = re.compile(r"(에도|이면|에|인가요|인가|이야|야|나요|까|는지|은지|인지|줘|세요|어요|아요|여쭤|죠|니|냐|뭐야|어때|었어|였어|어|은|는|을|를|이|가)\s*[?？!。.]*$")
WH_WORDS = re.compile(r"(무슨\s*요일에|무슨|얼마나|얼마|무엇|뭐|어디서|어디|언제까지|언제부터|언제|어떻게|몇\s*시까지|몇\s*시|며칠|왜|누구|어떤 것|어떤게|뭔가요)(였어|었어|인가요|인가|야|나요|까|는지|은지|인지|어)?\s*[?？!。.]*\s*$")


REQUEST = re.compile(r"\s*(좀\s*)?(했어|했나요|했니|됐어|됐나요|되었어|되었나요|나왔어|말했어|정했어|정해졌어|알려\s*줘|알려\s*주세요|알려|설명해\s*줘|계산해\s*줘|계산해|정리해\s*줘|해\s*줘|"
                     r"(받아|써|해|신청해|청구해|예약해)야\s*(돼|해|하나요|할까)?|(신청|청구|예약|처리)?해|(다\s*)?받아|"
                     r"있어|있나요|있니|돼|되나요|대상이야|이야)\s*[?？!.]*$")


KEEP_TERMS = ("평가", "단가", "공사비", "기성")


def strip_endings(text: str) -> str:
    """문장 끝의 의문 어미·요청 동사·조사 꼬리를 벗겨 주제만 남긴다."""
    topic = REQUEST.sub("", text.strip()).strip()
    topic = WH_WORDS.sub("", topic).strip()  # 의문사는 주제가 아니라서 통째로 뺀다
    topic = re.sub(r"\s+(어떻게|무슨|언제|어디서|어디|얼마나|왜)\s+", " ", topic)  # 문장 가운데 의문사도 뺀다
    for _ in range(3):
        if topic.endswith(KEEP_TERMS):  # '매입가'·'감가'의 '가'는 조사가 아니다
            break
        stripped = ENDINGS.sub("", topic).strip()
        if stripped == topic:
            break
        topic = stripped
    return topic


def echo_frame(question: str) -> str:
    """질문의 주제를 그대로 되울리는 첫 문장. 답변이 질문에 직접 답하고 있다는 것을 보여 준다."""
    topic = strip_endings(question)
    if len(topic) < 2:
        return "회의 기록에서 확인한 내용입니다."
    return f"{topic}에 대해 회의 기록에서 확인한 내용입니다."


class MockLLM:
    name = "mock-extractive"
    GENERIC = {"얼마", "얼마야", "얼마나", "내용", "무엇", "언제", "누구", "어디", "이유", "알려줘", "정리", "요약",
               "어떤", "어떻게", "해야", "있어", "인가", "인가요", "뭐야", "궁금해", "며칠", "방법",
               # 회의 기록 어디에나 나오는 말 — 이 말만 겹친다고 주제가 같은 문장이 아니다
               "회의", "회의에서", "회의록", "현장", "관련", "그거", "그건", "이거", "결정", "결정된", "결정한", "내용", "얘기",
               "말한", "했어", "나왔어", "정했어", "됐어", "말했어", "지난주", "이번", "최근", "공정회의", "공정회", "주간",
               # 직책은 메타데이터(발언자)로 거르는 말이다 — 발언 문장에는 '소장'이 아니라 이름이 남는다
               "소장", "대리", "과장", "감독관", "관리자"}

    @staticmethod
    def _body(src: str) -> tuple[str, str]:
        """'문서 > 섹션: 본문' 형식에서 (섹션 제목, 본문)을 분리한다."""
        head, _, body = src.partition(": ")
        return (head.split(" > ")[-1], body) if " > " in head else ("", src)

    @staticmethod
    def _sentences(heading: str, body: str) -> list[str]:
        if " / " in body and ": " in body:  # 표의 한 행('열: 값 / 열: 값')은 그 자체가 한 문장이다
            return [body]
        out = []
        for line in body.splitlines():
            # 자막 묶음은 '화자: 발언' 줄이다. 발언 하나는 쪼개지 않는다 — '마모 발견 → 3톤 제한'처럼
            # 한 사람이 한 번에 말한 이유와 결정이 문장으로 갈라지면 답에서 결정이 빠진다
            if SPEAKER_RE.match(line):
                out.append(line.strip())
            else:
                out += [x for x in split_sentences(line) if not x.startswith("작성:")]
        return out

    PARTICLES = re.compile(r"(에서|으로|은|는|이|가|을|를|의|에|로|도|만|처럼|부터|까지)$")

    @classmethod
    def stem(cls, word: str) -> str:
        """조사를 떼낸 어간. '보증은' → '보증' — 조사가 붙은 질문 단어도 출처 문장과 맞게 한다."""
        while True:
            new = cls.PARTICLES.sub("", word)
            if new == word or len(new) < 2:  # '감가'의 '가'처럼 단어의 일부를 조사로 오인해 자르지 않는다
                return word
            word = new

    YEAR_RE = re.compile(r"\d{4}(?=년)")
    FLOOR_RE = re.compile(r"\d+(?=층)")

    def answer(self, question: str, sources: list[str]) -> str:
        topic = []
        for w in words(question):
            w = self.stem(w)
            if len(w) < 2 or w in self.GENERIC:
                continue
            topic.append(w)
        topic_grams = set(bigrams(" ".join(topic)))
        q_grams = set(bigrams(question))
        q_years = set(self.YEAR_RE.findall(question))
        q_floors = set(self.FLOOR_RE.findall(question))
        scored = []
        for n, src in enumerate(sources, 1):
            heading, body = self._body(src)
            for pos, sent in enumerate(self._sentences(heading, body)):
                ctx = f"{heading} {sent}"
                g = set(bigrams(ctx))
                # 질문 핵심어의 절반 이상이 문장(또는 글자 2-gram)에 있어야 주제가 맞는 문장으로 본다.
                # 한 단어만 겹치는 문장('주행거리 상태는 정상')을 '주행거리 감가 기준' 답으로 쓰지 않게 한다.
                low = ctx.lower()
                word_cov = sum(w in low for w in topic) / max(len(topic), 1)
                gram_cov = len(topic_grams & g) / max(len(topic_grams), 1)
                topical = not topic or word_cov >= 0.5 or gram_cov >= 0.75
                if not topical:
                    continue
                # 층·차수가 다르면 다른 대상이다('5층 슬래브'를 물었는데 '3층 슬래브' 문장으로 답하지 않는다)
                if q_floors and not (q_floors & set(self.FLOOR_RE.findall(ctx))):
                    continue
                score = len(q_grams & g) / max(len(q_grams), 1) + 0.3 * sum(w in low for w in topic)
                score += 0.15 * (1 - (n - 1) / len(sources))       # 리랭킹 순위가 높은 출처를 우선
                # 질문에 연도가 있는데 문장의 연도가 하나도 겹치지 않으면 시제가 다른 문장이다
                if q_years:
                    s_years = set(self.YEAR_RE.findall(ctx))
                    if s_years and not (q_years & s_years):
                        score *= 0.3
                scored.append((score - pos * 0.01, n, pos, sent))
        if not scored:
            return NOT_FOUND
        best = max(s[0] for s in scored)
        picked, per_src, seen = [], {}, set()
        is_row = lambda t: " / " in t and ": " in t  # noqa: E731 — 표의 한 행('열: 값 / 열: 값')
        prose_best = max((sc for sc, _, _, t in scored if not is_row(t)), default=0.0)
        for score, n, pos, sent in sorted(scored, reverse=True):
            if score < best * 0.5 or per_src.get(n, 0) >= 2 or len(picked) >= 4 or sent in seen:
                continue
            # 문장으로 된 근거가 충분하면 표의 행은 아주 잘 맞을 때만 쓴다(답이 '열: 값' 나열로 지저분해지지 않게)
            if is_row(sent) and prose_best >= best * 0.5 and score < best * 0.9:
                continue
            per_src[n] = per_src.get(n, 0) + 1
            seen.add(sent)
            picked.append((n, pos, sent))
        picked.sort(key=lambda x: (x[0], x[1]))
        lines = [f"- {sent} [{n}]" for n, _, sent in picked]
        return "\n".join([echo_frame(question), *lines])


class RemoteLLM:
    def __init__(self, provider: str, key: str):
        self.provider, self.key = provider, key
        self.name = settings.gemini_model if provider == "gemini" else settings.openai_model

    def answer(self, question: str, sources: list[str]) -> str:
        prompt = build_prompt(question, sources)
        if self.provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.name}:generateContent"
            body = {"system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                    "contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0}}
            r = httpx.post(url, headers={"x-goog-api-key": self.key}, json=body, timeout=30)  # 키를 URL 에 넣지 않는다 — 오류 메시지·로그에 URL 이 찍힌다
            r.raise_for_status()
            return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        r = httpx.post("https://api.openai.com/v1/chat/completions", timeout=30,
                       headers={"Authorization": f"Bearer {self.key}"},
                       json={"model": self.name, "temperature": 0,
                             "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                                          {"role": "user", "content": prompt}]})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


_SECRET_PATTERNS = [re.compile(r"(?i)([?&]key=)[^&\s'\"]+"), re.compile(r"(?i)(bearer\s+)[\w.\-]+"),
                    re.compile(r"()\bAIza[\w\-]{20,}"), re.compile(r"()\bAQ\.[\w.\-]{20,}"),
                    re.compile(r"()\bsk-[\w\-]{16,}")]


def redact(text: str) -> str:
    """API 키처럼 보이는 값을 가린다(쿼리 key=, Bearer 토큰, Gemini AIza·AQ. 키, OpenAI sk- 키)."""
    for p in _SECRET_PATTERNS:
        text = p.sub(lambda m: m.group(1) + "***", text)
    return text


def safe_error(e: Exception) -> str:
    """화면·로그에 남겨도 되는 LLM 오류 요약 — 요청 URL·헤더는 빼고 상태 코드와 제공자 메시지만, 키는 가린다."""
    if isinstance(e, httpx.HTTPStatusError):
        try:
            msg = e.response.json().get("error", {}).get("message", "")
        except Exception:
            msg = ""
        return redact(f"HTTP {e.response.status_code} {e.response.reason_phrase} {msg[:160]}".strip())
    if isinstance(e, httpx.TimeoutException):
        return "응답 시간 초과"
    if isinstance(e, httpx.HTTPError):
        return f"네트워크 오류({type(e).__name__})"
    return redact(f"{type(e).__name__}: {e}")[:200]


def is_not_found(answer: str) -> bool:
    """모델이 근거 없음을 글머리표('- 자료에서 확인되지 않습니다.')로 써도 근거 없음으로 본다."""
    return answer.strip().lstrip("-•* ").startswith(NOT_FOUND)


def make_llm():
    if settings.openai_key:
        return RemoteLLM("openai", settings.openai_key)
    if settings.gemini_key:
        return RemoteLLM("gemini", settings.gemini_key)
    return MockLLM()


# 비용 계산 (Day004). 단가는 예시 가정값이며 실제 계약 단가로 바꿔서 쓴다.
PRICE_PER_1M = {"mock-extractive": (0.0, 0.0), "gemini-2.5-flash": (0.30, 2.50), "gpt-4o-mini": (0.15, 0.60)}
DEFAULT_PRICE = (0.30, 2.50)  # 표에 없는 모델(예: GEMINI_MODEL 로 바꾼 모델)은 이 가정값으로 계산한다
USD_KRW = 1400


def estimate_usage(model: str, prompt: str, answer: str) -> dict:
    tin, tout = max(1, len(prompt) // 2), max(1, len(answer) // 2)  # 한국어는 대략 2글자 = 1토큰
    pin, pout = PRICE_PER_1M.get(model, DEFAULT_PRICE)
    shadow_in, shadow_out = PRICE_PER_1M.get(settings.gemini_model, DEFAULT_PRICE)
    cost = (tin * pin + tout * pout) / 1e6 * USD_KRW
    shadow = (tin * shadow_in + tout * shadow_out) / 1e6 * USD_KRW
    return {"input_tokens": tin, "output_tokens": tout, "cost_krw": round(cost, 3),
            "cost_krw_if_gemini": round(shadow, 3)}
