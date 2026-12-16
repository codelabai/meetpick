# meetpick — 작업 인계 문서

현장 회의록 결정사항 RAG 챗봇(가상 한결건설 판교 현장). LG CNS AI캠퍼스 「MCP 기반 Agentic AI」 RAG 프로젝트 예시 —
**RAG 과정(Day002~043)에서 배운 기술만 쓴다(LangGraph·MCP·A2A 없음)**. 라이브: https://meetpick.streamlit.app · GitHub: https://github.com/codelabai/meetpick (branch `main`).

## 실행 · 검증

- 실행: `run.bat` 또는 `streamlit run ui/app.py` — 인가 서버(:8031)·API(:8030)는 화면이 자동으로 띄운다(boot_api, `app/` 코드 해시가 바뀌면 재기동).
- 테스트: `PYTHONUTF8=1 .venv/Scripts/python -m pytest tests/ -q` (82개, 약 20초 — pgserver 가 있으면 pgvector 풀의 끊김 복구도 실제 서버로 검사)
- 평가: `PYTHONUTF8=1 .venv/Scripts/python -m eval.run_eval` (골든 25 · Ragas 4지표 게이트 0.85 · 유출 탐침 8). 다시 돌리면 `eval/report.*` 의 시간 수치만 바뀐다 — 의미 있는 변화가 없으면 커밋하지 말고 되돌릴 것.
- 린트: `.venv/Scripts/python -m pyflakes ui/ app/ eval/ tests/`
- `.venv` 가 없으면: `py -3.11 -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt pyflakes`

## 선택 DB (없으면 메모리 모드)

- `DATABASE_URL`(Neon 등 Postgres+pgvector): 기동 때 청크 벡터를 `meetpick_chunks` 에 싱크(DROP+CREATE)하고 벡터 유사도를 SQL 로 계산(`app/search/pgstore.py`). 권한·메타 필터와 BM25 는 애플리케이션에 남긴다(유출 방지). `/health` 의 `vector` 가 pgvector/memory. 실제 Neon 왕복은 미검증 — SQL·폴백은 `tests/test_pgstore.py` 가 가짜 연결로 검증.
- `REDIS_URL`(Upstash 은 `rediss://`): 대화·캐시. 테스트는 conftest 가 두 URL 을 비워 항상 메모리 모드.

## 계정 (비밀번호 전부 demo1234)

- `hong.site` 홍기흥(원청 현장소장 — 전체 + [비공개: 소장] + step-up 열람 감사) · `kim.pm` 김모란(원청 공무 대리) · `lee.sub` 이오리(협력업체 다온골조, 회의 11건) · `park.client` 박미금(발주처 세움바이오, 회의 4건)
- 로그인: 아이디·비밀번호 폼(scope 를 비워 요청 → 인가 서버가 역할별 기본 scope). 시연 계정 목록은 `DEMO_LOGIN=1`(기본)일 때만 — 이때 폼은 시연 계정이 주인공이라 접힌 칸에 두고(로그인 실패 시 펼침), `DEMO_LOGIN=0` 이면 폼을 펼쳐 둔다. 연속 5회 실패 시 5분 잠금(`aserver.FAILS`), 계정별 솔트(`CREDENTIALS`), `audit:read` step-up 은 비밀번호 재입력 + 10분 토큰(만료되면 화면이 기본 토큰으로 복귀), 로그인 감사는 `state_dir/auth_audit.jsonl`(기본 data/state, 테스트는 임시 폴더).

## 데이터

- 테스트·평가는 커밋된 `data/`(기준일 2027-04-20 고정), 화면·API 는 오늘 날짜로 `data/live/<날짜>/` 를 생성해 쓴다(git 무시).
- **`data/make_data.py` 의 생성 로직을 바꾸면 `DATA_VERSION` 을 올릴 것** — 라이브(Streamlit Cloud)는 재배포해도 git 미추적 캐시가 남아서, 버전을 올리지 않으면 옛 데이터를 계속 서빙한다(cafepick '카픽' 잔재 사건과 같은 구조). 올린 뒤 `python data/make_data.py` 로 커밋 데이터를 다시 만들 것.

## UI 디자인 시스템 (2026-12-14 전면 개편 — '현장 사무소 결정 보드')

- **구조**: `ui/app.py`(부팅·라우터) → `mp_shell.topbar()`(전 페이지 공통 상단바) → `mp_public`(랜딩·현장 출입) / `mp_work`(상담+속성 패널 · 결정 대장 · 회의·조치 · 청킹 실험실 · 품질·감사). 부품은 `mp_kit`, 세션·OAuth·이동(`go()`)·step-up 은 `mp_client`. 랜딩은 소개형 `footer()`, 현장 출입은 짧은 화면에 맞춘 `footer(compact=True)`를 쓰고 CSS가 남는 세로 공간을 채워 푸터를 아래에 붙인다.
- **이동**: `ss.page` 하나. 공개 `landing`·`login`, 로그인 후 `mp_client.PAGES` 의 키(`chat`·`decisions`·`meetings`·`lab`·`quality`).
- **세션 기본값은 매 실행 `init_session()`** 으로 채운다 — 모듈 import 시점에 채우면 두 번째 브라우저 세션부터 키가 없어 화면이 죽는다.
- **Tailwind**: `ui/tailwind.css` 는 미리 컴파일해 커밋한다(Streamlit Cloud 에 Node 불필요). ui/*.py 의 클래스를 바꾸면 `npm install` 후 `npm run build:css`. preflight 는 꺼져 있고 테마 색(bp·safety·hazard·cyan·leaf·rose…)은 `ui/tailwind.config.js`. 클래스는 완전한 문자열로 쓸 것(f"bg-{tone}" 금지 — `mp_kit.TONE` 같은 맵 사용).
- **theme.css**: Streamlit 위젯 재단장 + 현장 테마 장식(안전 테이프 · DWG 번호 · REV 삼각형 · 개정 이력표 · 표제란 · 공정표 스트립 · 안전 표지 카드). **CSS 파일에 왼쪽 꺾쇠 문자를 쓰지 말 것** — st.html 의 DOMPurify 가 style 태그를 통째로 지운다(주석 포함).
- **HTML 은 `mp_kit.html()`(= st.html)**. st.html 은 인라인 `<svg>` 와 `data:image/svg+xml` 을 지우므로 **공정표 스트립만 `mp_kit.svg()`(= st.markdown unsafe)** 로 그린다. PNG data URI(아바타)·`<abbr>`·`<sup>`·Font Awesome `<i>` 는 st.html 에서 살아남는다.
- **위젯 카드**는 HTML 로 감싸지 말고 `st.container(key=...)` → CSS `.st-key-<키>`. 키 접두사: `sec-`(랜딩 전폭 섹션) `pg-`(페이지 셸) `card-`(카드) `acct-`(출입 명부 행) `dec-`(결정 대장 안건). 키의 `.` 은 클래스에서 `-` 로 바뀐다(`in_hong.site` → `.st-key-in_hong-site`).
- **반응형**: 900px 이하에서 `st.columns` 만 세로로 쌓는다(`[data-testid=stHorizontalBlock]:has(> [data-testid=stColumn])`), 상단 메뉴는 둘째 줄 가로 스크롤, 공정표·표는 가로 스크롤. 상단 메뉴 폭은 감싸는 `stLayoutWrapper` 에 걸어야 한다(기본 `flex: 1 1 128px` 이라 줄어들어 잘린다).
- **폰트·아이콘·사진**: 본문 Pretendard(눈누, `.streamlit/config.toml` `font`) · 헤드라인 G마켓 산스 Bold(눈누, jsDelivr fonts-archive — 굵기 300/500/700뿐이라 `.font-display`는 700 고정) · 라벨 Oswald · 코드 IBM Plex Mono(구글, `mp_kit.WEB_FONTS`) · Font Awesome 6.5.2 free(이름이 free 세트에 있는지 확인할 것) · 사진 Unsplash(`mp_kit.IMG`, theme.css 히어로·CTA 배경 — 장면을 눈으로 보고 고름).
- **파비콘·로고**: `ui/assets/mark.svg`·`favicon.png`·`favicon-32.png`·`apple-touch-icon.png`(index.html 포트폴리오도 사용). 고치려면 `python ui/assets/make_brand.py`.
- **랜딩 수치**는 로그인 전이라 API 대신 커밋된 `eval/report.json` 을 읽는다 — 평가를 다시 돌려 의미 있는 변화가 생기면 랜딩 숫자도 같이 바뀐다.

## 화면 검증 팁

- Playwright(Chromium)로 1440 · 900 · 390 폭 확인. Streamlit 은 `main.stMain` 이 스크롤하므로 full_page 대신 뷰포트 높이를 크게 잡는다.
- 질문 후에는 rerun 이 이어져 **잠깐 chat_input 이 2개**가 된다(stale 요소) — 메시지 수가 늘고 input 이 1개가 될 때까지 기다린 뒤 다음 동작을 할 것. 로그인 직후 캡처도 몇 초 기다리지 않으면 흐리게(stale) 찍힌다.
- Git Bash 에서 Windows Python 으로 한글 인자를 넘기면 깨진다 — UTF-8 파일로 넘길 것.
- 파이썬 UI 모듈을 고친 뒤에는 Streamlit 을 재시작하고 확인할 것(CSS 는 매 실행 다시 읽어서 바로 반영된다).
- `docs/images/` 15장(1440×1000)은 readme·index.html 이 쓴다. UI 를 바꾸면 같은 파일명으로 다시 찍을 것.
