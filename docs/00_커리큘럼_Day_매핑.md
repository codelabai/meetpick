# 커리큘럼 Day 매핑 — meetpick

RAG 프로젝트(Day044~055)는 Day002~043 에서 배운 기술만 씁니다(LangGraph·MCP 없음).
meetpick 이 무게를 둔 날은 **Day028(청킹 전략 비교)** 과 **Day029(메타데이터 설계)** 입니다 — 굵게 표시.
'검증' 열은 그 기술이 실제로 동작함을 보여 주는 테스트 이름이나 리포트 항목입니다.

## 백엔드 · 인증 (Day002~022)

| Day | 주제 | meetpick 적용 | 코드 | 검증 |
|---|---|---|---|---|
| 002 | 비동기 Python | 문서 20종을 `asyncio.gather` + `to_thread` 로 병렬 파싱 | `app/ingest/index.py` `build_async()` | 서버 기동 로그 `index_ready` |
| 003 | LLM API·tool use·캐싱 | 모의/실제 겸용 LLM, 조치 계산 도구(기한·지연), 답변 캐시 | `app/answer/llm.py` `app/answer/tools.py` | `test_my_actions_and_overdue` |
| 004 | 골든셋·비용 계산 | 답변마다 토큰·원화 비용, 골든셋 자동 채점 | `estimate_usage()` `eval/run_eval.py` | `eval/report.md` |
| 005 | AI 거버넌스·OWASP LLM | 사람 평가·기록 조작·법률 판단·개인 연락처 거부, 토큰 버킷 | `app/answer/policy.py` | `test_refusals` |
| 006 | FastAPI 구조 | 단계별 패키지 `ingest/ search/ answer/ security/` | `app/` | - |
| 007 | DI·Pydantic v2 | `require(*scopes)` 의존성, 질문 스키마 검증 | `app/main.py` | `test_validation_error` |
| 008 | SSE·WebSocket | `/chat/stream` SSE + `/ws/chat` WebSocket(첫 메시지 토큰 인증) | `app/main.py` | `test_sse_order` `test_websocket_chat` |
| 009 | OAuth 2.1 + PKCE | 미니 인가 서버: 인가 코드만, S256 필수, 코드 1회용 60초, redirect_uri 정확히 일치 | `app/security/aserver.py` `pkce.py` | `test_oauth.py` |
| 010 | OIDC·Rate Limit·구조화 로그 | id_token(nonce·org) 발급·검증, 사용자별 토큰 버킷, JSON 접근 로그 | `oidc.py` `ratelimit.py` `access_log` | `test_id_token_nonce_and_audience` `test_token_bucket_429` |
| 011 | PRM (RFC 9728) | `/.well-known/oauth-protected-resource`, 401 `WWW-Authenticate: resource_metadata=` | `app/main.py` | `test_prm_discovery_chain` |
| 012 | Resource Indicator (RFC 8707) | `resource=` → access_token `aud`, 미등록 리소스 `invalid_target` | `aserver.py` | `test_authorize_rejections` |
| 013 | Confused Deputy 차단 | 다른 API용 토큰·id_token 을 access_token 자리에 넣기 거절, 소속을 바꾼 위조 토큰 거절 | `tokens.py` `oidc.py` | `test_auth_failures_six` |
| 014 | PostgreSQL + pgvector | **선택 적용** — `DATABASE_URL` 을 설정하면 기동 때 청크 벡터를 pgvector 에 싱크하고 벡터 유사도를 SQL cosine 거리(`<=>`)로 계산. 권한·메타 필터는 애플리케이션에 남겨 정보 유출을 막고, 비우거나 실패하면 메모리(파이썬) 계산 | `app/search/pgstore.py` `retriever.search()` | `test_pgvector_search_matches_memory` |
| 015 | Redis 대화·캐시 | 대화 기록 30분 TTL(안건·회의 ID 포함 → 멀티턴), (사용자, 질문) 답변 캐시. URL 없거나 연결 실패면 메모리. Upstash(TLS `rediss://`) 지원 | `app/answer/memory.py` | `test_cache_is_per_user` |
| 016 | Scope challenge·Step-up | 현장소장은 로그인 때 `audit:read` 를 받지 않고, 열람 감사를 열 때 403 힌트로 권한 상승. 다른 사람은 인가 서버가 거절 | `/audit`, 화면 품질·감사 시트 | `test_stepup_audit` `test_stepup_scope_is_issued_only_to_site_head` |
| 017 | OBO | **해당 없음** — 하위 서비스 호출이 없음 | - | - |
| 019 | Neo4j·compose healthcheck | **GraphRAG 미채택**(아래 038). compose healthcheck 는 작성 | `docker-compose.yml` | Docker 실행은 미검증 |
| 020 | Streamlit 채팅 UI | '현장 사무소 결정 보드': 랜딩·현장 출입(로그인), 상단 메뉴(`ss.page` 라우팅), 공정표 스트립(SVG 간트), 속성 패널·표제란, `st.chat_message`·`st.chat_input`, Tailwind 반응형 | `ui/app.py` `ui/mp_*.py` | 화면 캡처 15장 (1440·900·390 폭) |
| 021 | 백엔드 통합 | 인가 서버 + 리소스 API + 화면을 한 컨테이너에서 자식 프로세스로 기동 | `boot_api()` | 클라우드 배포 |
| 022 | 인증 실패 6종 | 없음·형식 오류·서명 위조·만료·aud 불일치·iss 불일치 → 401 | `tests/test_api.py` | `test_auth_failures_six` |

## 문서 인입 (Day023~029)

| Day | 주제 | meetpick 적용 | 코드 | 검증 |
|---|---|---|---|---|
| 023 | 프롬프트 CoT·Few-shot·ReAct | 시스템 프롬프트(최신 결정 우선 규칙 포함) + 화자 형식 Few-shot + CoT 지시, 생각→행동→관찰 기록(trace) | `llm.py` `service.py` | API 응답 `trace.steps` |
| **024** | **공통 Element 스키마** | 8개 파서가 같은 `Element(kind, heading, text, restrict, meta)` + 파일 안 메타데이터(`file_meta`)를 돌려줌. 신규 형식 **VTT**(NOTE·`<v 화자>`·비공개 NOTE 블록) · **SRT**(`[화자]`) · **EML**(헤더·인용 제거·서명 분리) | `app/ingest/parsers.py` | `test_vtt_note_metadata_voice_and_secret_block` `test_eml_headers_and_quote_removal` |
| 025 | HWP·HWPX | **해당 없음** — 현장 회의 기록은 DOCX·자막·메일. HWP 는 buddypick 에서 다룸 | - | - |
| 026 | DOCX·XLSX·PPTX | DOCX 머리 표 = 회의 메타데이터·Heading = 안건·`[비공개: …]`, XLSX 조치 대장 행, PPTX 슬라이드 | `parse_docx/xlsx/pptx()` | `test_srt_and_docx_and_pptx` |
| 027 | 스캔 OCR | **해당 없음** — carpick-rag 에서 다룸 | - | - |
| **028** | **청킹 전략 비교** | fixed·recursive·semantic·parent-child + 회의 전용 **turn**(발언 1개)·**agenda**(안건이 바뀌는 곳에서 발언 묶기 + 메타 머리말). 같은 검색으로 hit@1·recall@4·결정 완결성·옛 결정 1위 비율 실측 → agenda 채택 | `app/ingest/chunking.py` `index._chunk()` `eval/compare.chunking_compare()` | `test_every_strategy_keeps_permissions` · 리포트 '청킹 전략 비교' |
| **029** | **개인정보 마스킹·메타데이터 설계** | 마스킹: 숫자 + **읽은 숫자**('공일공 팔팔이사에…'), 조사 앞에서도. 메타데이터: 출처 3곳(매니페스트·파일 안·내용 추출) → 회의 ID·종류·일시·차수·참석자·화자·자막 시각·안건·결정/보류/조치. **자기질의**로 질문 → 필터 | `masking.py` `index.py` `domain.parse_filter()` | `test_masking_digits_spoken_and_josa` `test_parse_filter_dates_types_ordinal_speaker` · 리포트 '메타데이터 필터' |

## 검색 · 권한 (Day030~038)

| Day | 주제 | meetpick 적용 | 코드 | 검증 |
|---|---|---|---|---|
| 030 | 임베딩 비교·쿼리 재작성 | 해시 임베딩 3종(word·bigram·현장 동의어), 바꿔 말한 질문 8개로 recall@k. 질문 표현 → 기록 표현('외장재' → '외벽 마감재', '타설일' → '타설') | `embedding.py` `domain.expand_query()` | 리포트 '임베딩 비교' |
| 031 | 하이브리드 검색 | 메타 필터로 후보를 좁힌 뒤 BM25·벡터 순위를 RRF 로 결합 | `app/search/retriever.py` | `test_filter_scopes_search` `test_hybrid_finds_spoken_detail` |
| 032 | 리랭킹 | 교차 점수 리랭커(핵심어·벡터·안건 일치) + 동점 시 나중 기록 우선(+0.02) | `rerank_score()` `search()` | 리포트 MRR(0.885 → 0.885, 효과 없음을 그대로 기록) |
| **033** | **문서 단위 권한** | 역할 표 대신 **회의 참석 관계**: 참석자 + 참석자의 소속 회사(+ shared_with). 원청은 원장 전체, 원가검토회의는 원청만 | `domain.Access` `index._access()` | `test_visibility_follows_attendance` |
| **034** | **청크(구역) 단위 권한** | DOCX `[비공개: 원청/소장]` 안건, VTT `NOTE 비공개 시작/끝` 발언. 구역은 회의 공개 범위를 좁히기만(`tighten`). 조치 대장 행은 그 조치를 낸 회의의 범위를 상속 | `Access.tighten()` `index._load_doc()` | `test_action_rows_inherit_meeting_scope` `test_summary_respects_secret_agenda` |
| 035 | 거부 정책·인용 무결성 | 근거 없음(+문의처)·보이지 않는 회의는 존재도 숨김, 사람 평가·기록 조작·법률·연락처 거부, **출처에 없는 숫자** 검출 | `policy.py` `service._no_evidence()` | `test_citation_integrity_catches_wrong_date` `test_invisible_meeting_gives_no_evidence` |
| **036** | 엔티티·관계 추출 (제약된 스키마) | 문장 → {결정·보류·조치·보고} × 결정 안건 19개(사전). 같은 회의 안 중복은 직접 언급한 문장 우선 | `index.classify()` `_extract_records()` | `test_classify_sentences` |
| 037 | 그래프 질의·공유 ID | 결정 기록이 청크 ID 를 공유 → 결정 이력 줄마다 근거 청크 번호 | `index.lineage()` | `test_lineage_slab3` |
| 038 | GraphRAG 사용 판단 | **미채택**: 결정 이력은 '같은 안건을 시간순으로' 한 종류·한 방향 관계라 안건 ID + 정렬로 충분. 대신 결정 이력 경로의 효과를 번복 오답률로 실측(0.25 → 0.0) | `eval/compare.lineage_compare()` | `test_golden_gate_and_leakage` |

## 평가 (Day039~043)

| Day | 주제 | meetpick 적용 | 코드 | 검증 |
|---|---|---|---|---|
| 039 | 골든셋 25문항·평가자 보정 | 유형 할당(정상8·메타필터4·결정이력4·조치2·권한3·근거없음2·정책2) 검사, 결정이력 문항은 **옛 결정(stale) 표현 필수**, 사람 평가자 kappa, judge 기준값 보정, 평가 질문-프롬프트 중복 검사 | `eval/golden.jsonl` `calibration.jsonl` `run_eval.py` | `test_golden_gate_and_leakage` |
| 040 | Ragas 4지표 | 같은 정의로 오프라인 계산. 내용어가 없는 질문('내 할 일 뭐 있어?')은 relevancy 평균에서 제외 | `eval/ragas_lite.py` | 리포트 |
| 041 | 통합·유출 0건 | 20종·89청크 권한 포함 색인, 유출 탐침 8종(소장 안건·회의 안 비공개 블록·음성 번호 포함) | `LEAK_PROBES` | `leak_count == 0` |
| 042 | 검색·권한·비용 비교 | 청킹 6종·메타 필터·결정 이력·검색 방식 4종·임베딩 3종·리랭킹·모델별 원가 | `compare.py` | 리포트 |
| 043 | 품질 게이트 0.85 | 4지표 모두 0.85 이상이어야 통과 | `quality_gate` | `test_golden_gate_and_leakage` |

## 정직하게 밝히는 단순화

| 항목 | 이 프로젝트 | 실제 서비스라면 |
|---|---|---|
| 결정 추출 | 규칙(접두어·서술어) + 안건 사전 | LLM 구조화 출력으로 같은 스키마를 채우고 사람 검수 |
| 자기질의 | 정규식 해석 | LLM 이 필터 JSON 생성 + 허용 값 검증 |
| 임베딩 | 해시 임베딩(의미 이해 없음) | BGE-M3 등 — 머리말·리랭커 효과는 다시 측정 |
| 회의 데이터 | 생성기가 기준일 기준 상대 날짜로 만든 20개 문서 | 회의 시스템·메일 서버·녹화 STT 연동 |
| 저장소 | 인메모리 색인, Redis 선택 | pgvector + Redis |
