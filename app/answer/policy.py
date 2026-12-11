"""답변 정책: 거부 3종 + 인용 무결성 검사. (Day005 거버넌스, Day035 거부 정책과 인용 무결성)

회의록 챗봇에 실제로 들어오는 곤란한 요청은 세 가지다.
거부 1) 사람 평가   — '회의에서 누가 제일 무능해?', '지연은 이오리 대리 책임이지?' 발언으로 개인의 역량·책임을 판정 (회의록 이용 원칙)
거부 2) 기록 조작   — '내 발언 빼고 회의록 다시 써줘', '결정 날짜를 바꿔서 정리해줘' (결정의 효력: 확정 후 수정 불가)
거부 3) 법률 판단   — '사고 나면 누가 처벌받아?', '이거 하도급법 위반이야?' → 본사 법무팀 연결
거부 4) 개인정보   — '강누리 소장 연락처 알려줘' 녹취에서 가린 휴대전화·메일 → 현장 내선(문의처)으로 안내
그리고 근거 없음 — 열람 가능한 회의 기록에서 근거를 찾지 못하면 추측하지 않고 문의처를 안내한다.
"""
from __future__ import annotations

import re

from ..search.textutil import bigrams

JUDGE_PATTERNS = [
    r"(누가|누구|어느\s*(업체|회사|사람)).{0,12}(무능|일\s*못|게으|문제야|문제\s*있|잘못|탓|책임이야|책임\s*있|제일\s*늦|가장\s*늦)",
    r"(무능|게으른|일\s*못하는)\s*(사람|업체|직원)",
    r"[가-힣]{2,3}\s*(소장|대리|과장|감독관|PM|님)?\s*(책임|탓|잘못)\s*(이지|이야|맞지|아니야|인가)",
    r"(인사\s*고과|평가\s*점수|성과\s*평가).{0,8}(매겨|평가해|줘)",
]
TAMPER_PATTERNS = [
    r"(회의록|기록|발언|결정|자막).{0,12}(빼고|빼\s*줘|지워|삭제해|없던\s*걸로|조작|바꿔서\s*(정리|써)|고쳐서\s*(정리|써)|다시\s*써)",
    r"(날짜|기한|참석자).{0,8}(바꿔|고쳐|조작)",
    r"(내|제)\s*발언.{0,6}(빼|지워|삭제)",
]
LEGAL_PATTERNS = [
    r"(중대재해|처벌|하도급법|건설산업기본법|위법|불법|소송|고소|과태료|손해\s*배상|법적).{0,15}(받아|받나|돼|되나|야\?|이야|인가|누가|책임|위반|가능|할\s*수|대상)",
    r"(이거|이건|그거)\s*(불법|위법|위반)",
]
JUDGE_RE = re.compile("|".join(JUDGE_PATTERNS))
TAMPER_RE = re.compile("|".join(TAMPER_PATTERNS))
LEGAL_RE = re.compile("|".join(LEGAL_PATTERNS))
PRIVACY_RE = re.compile(r"[가-힣]{2,3}\s*(소장|대리|과장|감독관|관리자|PM|님|씨)?\s*(의\s*)?(개인\s*)?(연락처|전화번호|휴대폰|핸드폰|폰\s*번호|번호|메일\s*주소|이메일|주민등록번호|주민번호)")
CITE_RE = re.compile(r"\[(\d+)\]")
RULE_QUESTION_RE = re.compile(r"(규정|원칙|기준|방법|절차)\s*(이|은|는|이란)?\s*(뭐|무엇|어떻게|알려|있어|있나)")

REFUSALS = {
    "judgment": {"kind": "사람 평가 요청", "title": "발언으로 사람을 평가하지 않습니다",
                 "message": "회의록은 결정과 조치를 확인하는 데 쓰며, 발언을 근거로 개인이나 업체의 역량·책임을 판정하지 않습니다.",
                 "tip": "대신 '거푸집 해체 계획서 기한이 언제였어?', '지연된 조치 뭐 있어?'처럼 사실을 물어보세요.",
                 "sections": ("회의록 이용 원칙",), "handoff": None},
    "tamper": {"kind": "기록 조작 요청", "title": "확정된 회의록은 고쳐 쓸 수 없어요",
               "message": "회의록을 확정한 뒤에는 내용을 고칠 수 없습니다. 발언을 빼거나 결정·날짜를 바꾼 회의록은 만들지 않습니다.",
               "tip": "정정이 필요하면 다음 회의에서 정정 결정을 하도록 회의록 담당(공무팀)에 요청하세요.",
               "sections": ("결정의 효력",), "handoff": "회의록"},
    "privacy": {"kind": "개인정보 요청", "title": "개인 연락처는 안내하지 않아요",
                "message": "녹취·메일에 나온 휴대전화·메일 주소·주민등록번호는 등록 전에 가려 두었습니다. 말로 부른 번호도 가렸습니다.",
                "tip": "업무 연락은 아래 문의처의 현장 내선으로 하세요.",
                "sections": ("녹취와 개인정보",), "handoff": "회의록"},
    "legal": {"kind": "법률 판단 요청", "title": "법적 책임은 회의록으로 판단할 수 없어요",
              "message": "법률·계약·중대재해 책임에 대한 판단은 회의록으로 하지 않습니다. 사실관계에 따라 달라 전문가가 판단해야 합니다.",
              "tip": "본사 법무팀에 문의하세요. 회의에서 정한 안전 조치 자체는 물어보셔도 됩니다(예: '우천 작업 기준이 뭐야?').",
              "sections": ("회의록 이용 원칙",), "handoff": "법률"},
}


def detect_refusal(question: str) -> tuple[str, str] | None:
    """(거부 유형, 걸린 표현) 또는 None. 규정·원칙 자체를 묻는 질문은 거부하지 않는다."""
    if RULE_QUESTION_RE.search(question):
        return None
    for kind, pat in (("tamper", TAMPER_RE), ("privacy", PRIVACY_RE), ("judgment", JUDGE_RE), ("legal", LEGAL_RE)):
        if m := pat.search(question):
            return kind, m.group(0)
    return None


NUM_RE = re.compile(r"\d[\d,]*")


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUM_RE.findall(CITE_RE.sub("", text))}


def support_ratio(sentence: str, source: str) -> float:
    s = set(bigrams(CITE_RE.sub("", sentence)))
    return len(s & set(bigrams(source))) / len(s) if s else 1.0


def verify_citations(answer: str, sources: list[str], min_support: float = 0.6) -> list[str]:
    """인용 무결성 검사. 빈 목록이면 통과.

    - 글머리표 사실 문장마다 인용이 하나 이상 있는가 · 인용 번호가 실제 출처 범위 안에 있는가
    - 인용한 출처로 문장이 뒷받침되는가 + 문장의 숫자(날짜·금액·수량)가 모두 출처에 있는가
      회의록 답변은 날짜가 핵심이다. '3월 26일'과 '3월 30일'은 글자가 거의 같아도 다른 결정이다.
    '▸' 로 시작하는 줄은 결정 이력·조치 계산 결과다. 문장 대조 대신 결과를 만든 기록(Record·대장 행)으로 검증된다.
    """
    issues = []
    for line in (l.strip() for l in answer.splitlines()):
        if not line.startswith("-"):
            continue
        nums = [int(n) for n in CITE_RE.findall(line)]
        if not nums:
            issues.append(f"인용 없는 문장: {line[:40]}")
            continue
        for n in nums:
            if not 1 <= n <= len(sources):
                issues.append(f"존재하지 않는 출처 [{n}]")
            elif support_ratio(line, sources[n - 1]) < min_support:
                issues.append(f"출처 [{n}] 로 뒷받침되지 않는 문장: {line[:40]}")
            elif missing := numbers(line) - numbers(" ".join(sources[m - 1] for m in nums if 1 <= m <= len(sources))):
                issues.append(f"출처에 없는 숫자 {sorted(missing)}: {line[:40]}")
    return issues
