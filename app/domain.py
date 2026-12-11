"""도메인 규칙: 사용자(Principal) · 참석 관계 기반 권한(ReBAC) · 결정 안건 사전 · 자기질의(메타데이터 필터) 해석.

앞의 예시들은 역할(stockpick·carpick)이나 사원 속성(buddypick)으로 권한을 갈랐다.
회의록은 '누가 그 회의에 있었나'가 권한이다. 같은 협력업체 대리라도 참석한 회의록만 보고,
발주처 감독관은 공정회의 회의록을 보지 못한다. 권한이 회의 메타데이터(참석자) 자체에서 나온다.

  회의 공개 범위  참석자 + 참석자의 소속 회사 (+ 매니페스트 shared_with)     — 회의 운영 규정 '공개 범위'
  원청(한결건설)  현장 회의록 원장 보유 → 현장 모든 회의를 본다
  안건 비공개     [비공개: 원청] 원청만 · [비공개: 소장] 원청 현장소장 이상만 (회의 안의 일부 구역)
  원청 내부 회의  매니페스트 restrict=원청 (원가검토회의)
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from .config import settings

PRIME = "한결건설"
RANKS = {"대리": 1, "과장": 2, "관리자": 2, "감독관": 2, "PM": 2, "현장대리인": 2, "소장": 3, "현장소장": 3}


@dataclass(frozen=True)
class Principal:
    username: str
    name: str
    org: str          # 소속 회사
    role: str         # 직책 (현장소장·공무팀 대리 …)

    @property
    def is_prime(self) -> bool:
        return self.org == PRIME

    @property
    def rank(self) -> int:
        return max((v for k, v in RANKS.items() if self.role.endswith(k)), default=1)

    def label(self) -> str:
        return f"{self.org} · {self.role}"


@dataclass(frozen=True)
class Access:
    """청크 하나의 공개 범위. names·orgs 는 회의 참석 관계에서 만들어진다."""
    names: frozenset = frozenset()
    orgs: frozenset = frozenset()
    public: bool = False        # 규정·용어집처럼 현장 전원이 보는 문서
    restrict: str | None = None  # None · '원청' · '소장'

    def ok(self, p: Principal) -> bool:
        if self.restrict == "소장" and not (p.is_prime and p.rank >= 3):
            return False
        if self.restrict == "원청" and not p.is_prime:
            return False
        return self.public or p.is_prime or p.name in self.names or p.org in self.orgs

    def text(self) -> str:
        if self.restrict == "소장":
            return "비공개: 현장소장 이상"
        if self.restrict == "원청":
            return "비공개: 원청"
        if self.public:
            return "현장 전원"
        return "참석·공유: " + "·".join(sorted(self.orgs))

    def tighten(self, restrict: str | None) -> "Access":
        """구역 비공개는 회의 공개 범위를 '좁히기만' 한다(넓힐 수 없다)."""
        if not restrict:
            return self
        order = {None: 0, "원청": 1, "소장": 2}
        return Access(self.names, self.orgs, self.public, max(self.restrict, restrict, key=lambda r: order[r]))


# ---------------------------------------------------------------- 결정 안건 사전 (결정 이력·멀티턴·주제 일치)
# 같은 안건이 여러 회의·메일에서 다시 결정된다. 안건을 하나의 ID 로 묶어야 '최신 결정'과 '번복 이력'을 알 수 있다.
SUBJECTS = {
    "SLAB3": ("3층 슬래브 타설", ["3층 슬래브", "3층 타설", "3층 콘크리트"]),
    "SLAB4": ("4층 슬래브 타설", ["4층 슬래브", "4층 타설"]),
    "FACADE": ("외벽 마감재", ["외벽", "마감재", "외장재", "외장", "화강석", "복합패널", "패널"]),
    "CRANE": ("타워크레인 해체", ["타워크레인 해체", "크레인 해체"]),
    "CRANE_LOAD": ("타워크레인 인양 중량", ["인양 중량", "와이어로프", "중량 제한"]),
    "CRANE_TIME": ("타워크레인 사용 시간", ["크레인 사용 시간", "타워크레인 사용"]),
    "FLOOR": ("실험동 바닥 하중", ["바닥 하중", "실험동", "하중"]),
    "RAMP": ("주차장 램프 경사", ["램프", "주차장"]),
    "NIGHT": ("야간 작업", ["야간 작업", "야간", "소음 민원", "22시"]),
    "RAIN": ("우천 작업 기준", ["우천", "강우", "비가 오면", "비 오면"]),
    "REBAR": ("철근공 인원", ["철근공"]),
    "ZONE": ("작업 구역 조정", ["작업 구역", "2층 동측", "구역 조정"]),
    "ENTRY": ("협력업체 출입 명단", ["출입 명단", "신규 인원", "출입"]),
    "BILL": ("기성 청구", ["기성"]),
    "INCREASE": ("공사비 증액", ["증액", "공사비 협상", "증액 협상"]),
    "PENALTY": ("다온골조 지연 페널티", ["페널티", "지연 공제"]),
    "VE_SETTLE": ("외벽 VE 정산", ["정산", "VE 정산"]),
    "SCAFFOLD": ("비계 해체 통제", ["비계"]),
    "FORMWORK": ("거푸집 해체 계획서", ["거푸집 해체", "거푸집"]),
}
# '슬래브 타설'만 말하면 3층·4층 중 어느 것인지 모른다 — 층수가 없으면 질문 그대로 두고 둘 다 찾게 한다
_PAIRS = sorted(((a.lower(), sid) for sid, (_, al) in SUBJECTS.items() for a in [SUBJECTS[sid][0], *al]), key=lambda x: -len(x[0]))


def find_subjects(text: str) -> list[str]:
    """문장에 나온 결정 안건 ID를 문장 앞쪽부터. 겹치는 별칭은 더 긴 쪽이 이긴다('크레인 사용 시간' > '타워크레인')."""
    low, found, used = text.lower(), {}, []
    for alias, sid in _PAIRS:
        i = low.find(alias)
        if i < 0 or sid in found or any(a <= i < b or a < i + len(alias) <= b for a, b in used):
            continue
        found[sid] = i
        used.append((i, i + len(alias)))
    return sorted(found, key=found.get)


def subject_name(sid: str) -> str:
    return SUBJECTS[sid][0]


# ---------------------------------------------------------------- 자기질의: 자연어 → 메타데이터 필터 (Day029 메타데이터 설계)
MEETING_TYPES = {"공정회의": ["공정회의", "공정 회의", "주간 회의", "주간회의"], "안전점검회의": ["안전점검", "안전 점검", "안전회의", "안전 회의"],
                 "설계변경 협의": ["설계변경", "설계 변경"], "원가검토회의": ["원가검토", "원가 검토", "원가회의"],
                 "협력업체 조정회의": ["협력업체 조정", "조정회의", "조정 회의"], "발주처 보고": ["월간 보고", "월간보고", "발주처 보고"],
                 "메일": ["메일", "이메일"]}
ITEM_TYPES = {"결정": ["결정된", "결정한", "결정 사항", "결정사항", "정한 것", "정해진", "확정된"], "보류": ["보류"],
              "조치": ["조치 사항", "할 일", "액션", "숙제"]}
NUM_KO = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7}
ORDINAL_RE = re.compile(r"(\d+|첫|한|두|세|네|다섯|여섯)\s*(?:번째|차)\s*(공정회의|공정 회의|안전점검|설계변경|원가검토|협력업체|회의)?")
WEEKS_AGO_RE = re.compile(r"(\d+|한|두|세|네|다섯|여섯)\s*주\s*(?:전|째\s*전)")
MD_RE = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")


@dataclass
class MetaFilter:
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    date_label: str = ""
    meeting_types: tuple[str, ...] = ()
    speakers: tuple[str, ...] = ()
    item_type: str | None = None
    ordinal: int | None = None
    latest: bool = False           # '최근/마지막 회의'

    def empty(self) -> bool:
        return not (self.date_from or self.meeting_types or self.speakers or self.ordinal or self.latest)

    def chips(self) -> list[str]:
        out = []
        if self.date_label:
            out.append(f"기간: {self.date_label} ({self.date_from:%m-%d}~{self.date_to:%m-%d})")
        out += [f"회의: {t}" for t in self.meeting_types]
        if self.ordinal:
            out.append(f"차수: {self.ordinal}차")
        if self.latest:
            out.append("가장 최근 회의")
        out += [f"발언자: {s}" for s in self.speakers]
        if self.item_type:
            out.append(f"구분: {self.item_type}")
        return out

    def to_dict(self) -> dict:
        return {"date_from": self.date_from.isoformat() if self.date_from else None,
                "date_to": self.date_to.isoformat() if self.date_to else None, "date_label": self.date_label,
                "meeting_types": list(self.meeting_types), "speakers": list(self.speakers), "item_type": self.item_type,
                "ordinal": self.ordinal, "latest": self.latest, "chips": self.chips()}

    def match_meeting(self, meta: dict) -> bool:
        """회의 단위 조건(기간·회의 종류)."""
        d = dt.date.fromisoformat(meta["date"])
        if self.date_from and not (self.date_from <= d <= self.date_to):
            return False
        if self.meeting_types and meta.get("meeting_type") not in self.meeting_types:
            return False
        return True


def parse_filter(q: str, people: dict[str, tuple[str, str]], today: dt.date | None = None) -> MetaFilter:
    """규칙 기반 자기질의(self-query). 실제 서비스에서는 LLM 이 같은 스키마(JSON)로 채우게 한다(Day003 구조화 출력).

    기간: 지난주·이번 주·지지난주·N주 전·지난달·이번 달·어제·오늘·M월 D일
    회의: 공정·안전점검·설계변경·원가검토·협력업체 조정·발주처 보고·메일   차수: '3차 공정회의', '첫 번째'
    발언자: 사람 원장의 이름('홍기흥이 말한', '박미금 감독관')   구분: 결정·보류·조치
    """
    today = today or settings.today
    f = MetaFilter()
    mon = today - dt.timedelta(days=today.weekday())
    if "지지난주" in q or "지지난 주" in q:
        f.date_from, f.date_to, f.date_label = mon - dt.timedelta(days=14), mon - dt.timedelta(days=8), "지지난주"
    elif "지난주" in q or "지난 주" in q:
        f.date_from, f.date_to, f.date_label = mon - dt.timedelta(days=7), mon - dt.timedelta(days=1), "지난주"
    elif "이번 주" in q or "이번주" in q or "금주" in q:
        f.date_from, f.date_to, f.date_label = mon, mon + dt.timedelta(days=6), "이번 주"
    elif m := WEEKS_AGO_RE.search(q):
        n = int(m.group(1)) if m.group(1).isdigit() else NUM_KO[m.group(1)]
        f.date_from, f.date_to, f.date_label = mon - dt.timedelta(days=7 * n), mon - dt.timedelta(days=7 * n - 6), f"{n}주 전"
    elif "지난달" in q or "지난 달" in q:
        last = today.replace(day=1) - dt.timedelta(days=1)
        f.date_from, f.date_to, f.date_label = last.replace(day=1), last, "지난달"
    elif "이번 달" in q or "이번달" in q:
        nxt = (today.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        f.date_from, f.date_to, f.date_label = today.replace(day=1), nxt - dt.timedelta(days=1), "이번 달"
    elif "어제" in q:
        f.date_from = f.date_to = today - dt.timedelta(days=1)
        f.date_label = "어제"
    elif m := MD_RE.search(q):
        try:
            d = dt.date(today.year, int(m.group(1)), int(m.group(2)))
            if d > today + dt.timedelta(days=180):
                d = d.replace(year=today.year - 1)
            f.date_from = f.date_to = d
            f.date_label = f"{d.month}월 {d.day}일"
        except ValueError:
            pass
    for t, aliases in MEETING_TYPES.items():
        if any(a in q for a in aliases):
            f.meeting_types += (t,)
    if m := ORDINAL_RE.search(q):
        g = m.group(1)
        f.ordinal = 1 if g == "첫" else int(g) if g.isdigit() else NUM_KO.get(g)
    if re.search(r"(최근|마지막|가장 최근|직전)\s*(회의|공정회의|안전점검|설계변경|원가검토)", q):
        f.latest = True
    for name in people:
        if re.search(rf"{name}[^?]{{0,25}}(말한|한 말|발언|얘기한|말했|제안한|요청한|지시한)", q):
            f.speakers += (name,)
    for t, aliases in ITEM_TYPES.items():
        if any(a in q for a in aliases):
            f.item_type = t
            break
    return f


# ---------------------------------------------------------------- 질문 표현 → 기록 표현 (동의어)
SYNONYMS = {"외장재": "외벽 마감재", "외장": "외벽", "레미콘 업체": "레미콘", "타설일": "타설", "언제 붓": "타설",
            "크레인 철거": "타워크레인 해체", "철거": "해체", "방호망": "추락방호망", "할 일": "조치", "액션": "조치"}


def expand_query(text: str) -> str:
    out = text
    for k, v in SYNONYMS.items():
        if k in out and not (v in out and v not in k):   # '타설일' → '타설' 처럼 v 가 k 의 일부여도 바꾼다
            out = out.replace(k, v)
    return out
