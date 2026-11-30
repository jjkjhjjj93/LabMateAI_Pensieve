# PENSIEVE 아키텍처 설계안 (v0.1 — 승인됨)

> 구현하면서 달라진 부분은 [README의 "설계안 대비 변경 사항과 이유"](../README.md#8-설계안-대비-변경-사항과-이유)에 정리했습니다. 이 문서는 승인 시점의 설계안입니다.

연구자용 웹앱. 문헌 추천, 프로젝트 단위 연구 노트·파일 관리, 기록 기반 RAG, 할 일·일정, MSDS·법령 참고.

## 1. 확정된 결정

| 항목 | 결정 |
|---|---|
| 사용자 구성 | 지금은 로그인 없는 단일 사용자. 모든 테이블에 `user_id`를 두어(기본값 1) 다중 사용자 서버로 확장 가능 |
| 배포 | 코드는 GitHub 저장소, 실행은 로컬 스크립트 또는 `docker compose`. GitHub Actions로 테스트 CI |
| 문헌 소스 우선순위 | OpenAlex → arXiv → PubMed → Crossref → Semantic Scholar (DOI 기준 병합, 앞선 소스 메타데이터 우선) |
| 일정 연동 | **Outlook 대신 Google Calendar** (개인 Gmail 계정을 설정 화면에서 직접 연결). 원 요구사항 3.3의 Microsoft Graph/MSAL은 Google OAuth 2.0 + Calendar API로 대체 |
| LLM | 사용자가 입력한 API 키가 있으면 해당 공급자, 없으면 로컬 모델(Ollama) |

## 2. 가정 목록 (임의 결정 대신 기록 — 이견 있으면 알려주세요)

- **A1. "개인 구독 모델"의 의미**: ChatGPT Plus·Claude Pro 같은 채팅 구독은 API 사용 권한을 포함하지 않는다. 따라서 "사용자가 설정 화면에 입력한 API 키(Anthropic / OpenAI / Google Gemini)"로 해석한다. 키가 없으면 Ollama(로컬)로 동작하고, Ollama도 없으면 LLM 기능은 "LLM 미설정" 안내와 함께 비활성화된다(앱 자체는 동작).
- **A2. 임베딩 기본값**: 로컬 `sentence-transformers` 다국어 모델(`intfloat/multilingual-e5-small`, 384차원). 외부 임베딩 API는 옵션. 연구 데이터가 기본적으로 외부로 나가지 않게 하기 위함.
- **A3. 개발 DB 벡터 검색**: SQLite에서는 임베딩을 BLOB으로 저장하고 numpy 코사인 유사도로 전수 검색(개인 규모 수만 청크까지 충분). BM25는 SQLite FTS5. PostgreSQL에서는 pgvector + `tsvector`. 두 구현을 `SearchBackend` 인터페이스 뒤에 둔다.
- **A4. 작업 큐**: APScheduler(프로세스 내장) + DB `jobs` 테이블로 진행 상태 표시. Redis가 필요 없어 로컬 실행이 단순하다. 다중 사용자 배포 시 RQ로 교체 가능하도록 `enqueue()` 인터페이스만 노출.
- **A5. Google 권한**: `calendar.readonly`로 시작. Google Tasks 동기화(`tasks.readonly`)는 옵션(원 요구사항의 Microsoft To Do 대체). 일정 생성은 2차 단계이며 사용자 확인 후에만 등록.
- **A6. Google OAuth 클라이언트**: 사용자가 Google Cloud Console에서 직접 OAuth 클라이언트(데스크톱/웹)를 발급해 `.env`에 넣는다. 발급 절차는 README에 기술. "테스트" 상태 앱은 refresh token이 7일마다 만료되므로 재연결 안내 UI를 둔다.
- **A7. 비밀 저장**: OAuth 토큰과 사용자가 입력한 API 키는 Fernet(AES)으로 암호화해 DB에 저장. 마스터 키는 환경 변수 `PENSIEVE_SECRET_KEY`.
- **A8. 색상**: 진홍 `#841B2D`를 기준값으로 사용(흰색 대비 약 9.6:1, AA 충족). 공식 BI 값 확정 시 `tokens.css` 한 곳만 수정.
- **A9. MSDS·법령 API**: KOSHA MSDS Open API(공공데이터포털 키)와 국가법령정보센터 Open API(OC 값)는 사용자가 키를 발급해 넣는다. 키가 없으면 해당 검색은 안내 문구만 표시하고, MSDS PDF 업로드 구조화는 키 없이도 동작.
- **A10. 민감 파일**: 프로젝트·파일 단위로 `sensitive` 플래그를 두고, 켜져 있으면 로컬 임베딩 + 로컬 LLM으로만 처리. 로컬 LLM이 없으면 해당 파일은 RAG 답변 생성에서 제외하고 그 사실을 표시.
- **A11. 데모 데이터**: `scripts/seed_demo.py`로 가상 프로젝트·노트·문헌을 넣는다. 실제 논문처럼 보이는 가짜 DOI는 만들지 않고 "데모" 표시를 붙인다.
- **A12. Figure 추출**: PyMuPDF로 텍스트·캡션·페이지 썸네일, pdfplumber로 표 추출. 그래프 수치 판독은 비전 지원 LLM이 설정된 경우에만 켤 수 있는 옵션.
- **A13. i18n**: `react-i18next`, 기본 `ko`, `en` 리소스 골격 제공. LLM 출력 언어는 UI 언어를 따른다.

## 3. 폴더 구조

```
LabMateAI_Pensieve/
├─ README.md  .env.example  docker-compose.yml  .github/workflows/ci.yml
├─ docs/ARCHITECTURE.md
├─ backend/
│  ├─ pyproject.toml
│  ├─ alembic/                      # 마이그레이션
│  ├─ app/
│  │  ├─ main.py                    # FastAPI 앱, 라우터 등록, 스케줄러 시작
│  │  ├─ config.py                  # pydantic-settings (.env)
│  │  ├─ db.py  models/  schemas/   # SQLAlchemy 2.0 / Pydantic
│  │  ├─ api/                       # 라우터: interests, papers, feedback, profile,
│  │  │                             #   projects, notes, files, timeline, rag, todos,
│  │  │                             #   calendar, msds, laws, extraction, settings, jobs
│  │  ├─ core/
│  │  │  ├─ llm/        base.py anthropic.py openai.py gemini.py ollama.py cache.py prompts/
│  │  │  ├─ embedding/  base.py local_st.py openai.py
│  │  │  ├─ storage/    base.py local.py s3.py
│  │  │  ├─ search/     base.py sqlite_backend.py pg_backend.py hybrid.py(RRF)
│  │  │  ├─ crypto.py   # Fernet
│  │  │  └─ jobs.py     # APScheduler + jobs 테이블
│  │  ├─ services/
│  │  │  ├─ literature/ adapters/{openalex,arxiv,pubmed,crossref,semanticscholar}.py
│  │  │  │              collector.py dedupe.py summarizer.py
│  │  │  ├─ recommend/  scoring.py profile.py explain.py metrics.py
│  │  │  ├─ notes/      todo_extract.py versioning.py diff.py
│  │  │  ├─ rag/        chunkers/{note,pdf,table,code}.py indexer.py dateparse.py
│  │  │  │              retriever.py numeric.py answer.py
│  │  │  ├─ calendar/   google.py
│  │  │  ├─ safety/     kosha.py msds_parser.py law_api.py guard.py
│  │  │  └─ extraction/ figures.py params.py export.py
│  │  └─ data/
│  │     ├─ keyword_dictionary.json  # 대분류>중분류>키워드 (편집 가능)
│  │     └─ scoring_weights.yaml     # 추천 가중치
│  ├─ scripts/seed_demo.py
│  └─ tests/  unit/  test_scoring.py  test_feedback_simulation.py
│             rag_eval/{evalset.jsonl(≥30), run_eval.py}
└─ frontend/
   ├─ package.json  vite.config.ts
   └─ src/
      ├─ styles/tokens.css           # 색상 토큰 단일 출처
      ├─ i18n/{ko,en}.json
      ├─ api/                        # 타입드 fetch 클라이언트 (TanStack Query)
      ├─ components/  layout/Sidebar.tsx  ui/(Button, Card, Skeleton, EmptyState …)
      │               PaperCard.tsx  RagChat.tsx  TodayPanel.tsx
      └─ pages/  Home  Interests  Papers  Tasks  Notes(Project/Timeline/Editor)
                 Safety  Settings  Extraction
```

## 4. DB 스키마 (요약)

모든 테이블: `id`, `user_id`(기본 1), `created_at`, `updated_at`.

**관심 영역**
- `interest_sets`(name, is_active, free_text)
- `interest_keywords`(set_id, term, term_ko, category_path, weight[high|normal|low], source[dictionary|llm|manual])

**문헌·추천**
- `papers`(doi UNIQUE NULL, title, authors JSON, journal, published_date, abstract, url, oa_pdf_url, sources JSON, external_ids JSON, embedding)
- `paper_summaries`(paper_id, model, prompt_version, lang, summary, content_hash) — 캐시 키: (paper, model, prompt_version, lang)
- `recommendations`(paper_id, set_id, score, score_breakdown JSON, reason_text, batch_date)
- `feedback`(paper_id, verdict[like|dislike], reason_tags JSON, note)
- `preference_profile`(positive JSON, negative JSON, edited_by_user, version) — 방법론 태그, 저널 유형, 서술 특징
- `rec_metrics`(batch_date, top_n, shown, liked, like_ratio, cold_start)

**프로젝트·노트·파일**
- `projects`(name, description, status[active|on_hold|done], start_date, end_date, sensitive)
- `milestones`(project_id, title, due_date, done_at)
- `project_keywords`(project_id, keyword_id)
- `notes`(project_id, title, body_md, note_date, tags JSON, structured JSON{conditions, results})
- `files`(project_id, note_id NULL, filename, kind, sensitive) — 논리적 파일
- `file_versions`(file_id, version_no, sha256, size, storage_key, uploaded_at, source_note) — 해시 중복 감지, 이전 버전 보존
- `timeline` — 테이블이 아니라 notes/milestones/file_versions의 UNION 뷰

**RAG**
- `chunks`(source_type[note|pdf|table|code|msds|law], source_id, project_id, text, meta JSON{filename, page, version, row_range, date}, embedding, local_only) + FTS5/tsvector 인덱스
- `chat_sessions`(title, scope[all|project], project_id), `chat_messages`(session_id, role, content, citations JSON)

**할 일·일정**
- `todos`(title, priority, due_date, project_id, done, origin[manual|note|google_tasks], origin_ref)
- `oauth_accounts`(provider[google], email, scopes, token_encrypted)
- `calendar_events_cache`(account_id, event_id, title, start, end, location, fetched_at)

**안전·법령**
- `msds_records`(substance, cas_no, source[kosha|upload], source_url, retrieved_at, ghs JSON, handling, first_aid, exposure, file_version_id NULL)
- `law_bookmarks`(law_id, title, kind, effective_date, source_url, retrieved_at)

**Figure 추출**
- `extractions`(file_version_id | paper_id, status)
- `extracted_figures`(extraction_id, figure_no, caption, page, thumbnail_key, source_ref)
- `extracted_params`(extraction_id, name, value, unit, source_page, source_ref, confidence, needs_review, verified_by_user)

**시스템**
- `jobs`(kind, status, progress, message, result JSON), `llm_cache`(key_hash, response), `app_settings`(key, value_encrypted?)

## 5. API 목록 (`/api/v1`)

| 영역 | 엔드포인트 |
|---|---|
| 관심 영역 | `GET /dictionary` · `GET/POST /interest-sets` · `GET/PUT/DELETE /interest-sets/{id}` · `POST /interest-sets/{id}/activate` · `POST /interests/suggest`(자유 입력→키워드 후보) |
| 문헌 | `GET /papers?range=7d\|30d\|custom&from&to&set_id` · `POST /papers/refresh`→job · `POST /papers/search {query, years}`→job(직접 검색: LLM 검색 계획 → 소스 관련도순 조회 → 점수 → LLM 재정렬, `paper_searches` 테이블) · `GET /papers/searches` · `GET/DELETE /papers/searches/{id}` · `GET /papers/{id}` · `POST /papers/{id}/summarize` |
| 피드백·프로필 | `POST/DELETE /papers/{id}/feedback` · `GET/PUT /profile` · `POST /profile/reset` · `POST /profile/rebuild`→job · `GET /metrics/recommendation` |
| 프로젝트 | `GET/POST /projects` · `GET/PUT/DELETE /projects/{id}` · `…/milestones` CRUD · `GET /projects/{id}/timeline?types=` |
| 노트 | `GET/POST /notes` · `GET/PUT/DELETE /notes/{id}` · `GET /notes/todo-candidates` |
| 파일 | `POST /files`(업로드, 동명 파일→새 버전) · `GET /files/{id}` · `GET /files/{id}/versions` · `GET /files/{id}/versions/{v}/download` · `GET /files/{id}/diff?a=&b=` |
| RAG | `GET/POST /chat/sessions` · `GET/DELETE /chat/sessions/{id}` · `POST /chat/sessions/{id}/messages`(SSE 스트리밍) · `POST /index/rebuild`→job |
| 실험 최적화 | `POST /optimize/validate` · `GET /optimize/templates` · `GET/POST /optimize/campaigns` · `GET /optimize/latest` · `GET/DELETE /optimize/campaigns/{id}` · `PUT …/config`(새 버전) · `POST …/initial-design` · `POST …/runs` · `PATCH/DELETE /optimize/runs/{id}` · `POST …/results-upload` · `POST …/suggest`→job · `GET …/analysis` · `GET …/export?fmt=csv\|xlsx\|config&sheet` · `POST /optimize/imports` · `PUT /optimize/imports/{id}` · `POST /optimize/imports/{id}/check` · `GET …/note-preview` · `POST …/from-note` (테이블 opt_campaigns, opt_runs, opt_models, opt_suggestions, opt_imports; 엔진 `services/bo/` — 사양: [OPTIMIZATION_SPEC.md](OPTIMIZATION_SPEC.md)) |
| 할 일·일정 | `GET/POST /todos` · `PUT/DELETE /todos/{id}` · `GET /calendar/today` · `GET /calendar/upcoming` · `GET /calendar/range?start=&end=`(통합 캘린더: Google·내 일정·할 일 마감·마일스톤·노트) · `POST/PUT/DELETE /calendar/events`(내 일정, `local_events` 테이블 — Google에는 쓰지 않음) · `GET /auth/google/login` · `GET /auth/google/callback` · `DELETE /auth/google` |
| 안전·법령 | `GET /msds/search?q=` · `POST /msds/upload` · `GET /msds/{id}` · `GET /laws/search?q=&kind=` · `GET /laws/{id}` · `POST /laws/{id}/explain` |
| Figure 추출 | `POST /extractions`→job · `GET /extractions/{id}` · `PUT /extractions/{id}/params/{pid}` · `GET /extractions/{id}/export?format=csv\|xlsx` |
| 시스템 | `GET /jobs/{id}` · `GET/PUT /settings` · `GET /settings/privacy`(외부 전송 현황) · `GET /health` |

## 6. 핵심 로직 설계

**추천 점수** (`scoring_weights.yaml`)
```
score = w_kw·keyword_match + w_emb·sim(paper, liked_centroid)
      + w_prof·profile_match − w_neg·dislike_penalty
```
- 피드백 < 10건(콜드 스타트): `w_kw=1.0`, 나머지 0에 가깝게. 이후 가중치 파일 값으로 전환.
- `score_breakdown`을 저장해 "이 논문이 추천된 이유" 문구를 구성 요소별로 생성(LLM 없이 템플릿 기반 → 근거와 설명이 항상 일치).
- "이미 읽음" 사유는 주제 부정 신호로 쓰지 않는다.

**요약**: 초록만 입력, "초록에 없는 내용 금지" 시스템 프롬프트, 3~5문장(배경·방법·결과·의의), 하단 "초록 기반 요약" 표기. 초록 없으면 LLM 호출 없이 "초록 없음".

**RAG 파이프라인**
1. 질문 분석: 날짜 표현 → 날짜 필터(규칙 기반 우선, 실패 시 LLM), 수치 질문 여부 분류
2. 검색: 벡터 top-k + BM25 top-k → RRF 결합, 범위(project_id)·날짜 필터 적용
3. 수치 경로: 관련 CSV/XLSX를 pandas로 직접 로드 → LLM이 만든 **제한된 질의 스펙(JSON: 필터·집계 컬럼)** 을 실행(임의 코드 실행 없음) → 계산 결과와 사용한 행을 근거로 제시
4. 답변: 인용 번호 `[n]` 필수, 근거 점수가 임계값 미만이면 "기록에서 찾을 수 없습니다"
5. 인용 클릭 → `/notes/{id}#chunk` 또는 파일 뷰어의 페이지/행으로 이동

**안전 가드**: MSDS·법령 기능의 LLM 프롬프트는 조회·요약 전용. 합성·제조·무기화 절차 요청은 거절하도록 시스템 프롬프트 + 사전 분류. 법령 해설에는 "참고용이며 법률 자문이 아님" 고정 고지.

## 7. 화면 와이어프레임 (텍스트)

**공통 레이아웃**
```
┌────────────┬──────────────────────────────────────────────┐
│ PENSIEVE ◀ │                                              │
│ ⌂ 홈        │                                              │
│ ◎ 관심 연구 영역│              메인 영역                       │
│ ▤ 문헌 추천   │                                              │
│ ☑ 할 일·일정  │                                              │
│ ✎ 연구 노트   │                                              │
│ ⚠ 안전물질·법령│                                              │
│ ⚙ 설정       │                                              │
└────────────┴──────────────────────────────────────────────┘
 사이드바: 진홍 배경 + 흰 텍스트, 접으면 아이콘만(64px). 상단 가로 탭 없음.
```

**홈**
```
┌───────────────────────────────┬──────────────────────┐
│ 최신 문헌  [세트▾] [7일▾] [↻]    │ 오늘 할 일             │
│ ┌───────────────────────────┐ │ ☐ … (우선순위·마감)     │
│ │ 제목                       │ │ 오늘 일정 (Google)      │
│ │ 저널 · 날짜 · 원문 ↗        │ │ 10:00 랩미팅           │
│ │ 요약 3~5문장               │ ├──────────────────────┤
│ │ 초록 기반 요약 · 추천 이유 ⓘ │ │ 내 기록에 질문하기       │
│ │ [👍 좋아요] [관심없음 ▾사유] │ │ 범위: [전체 ▾]         │
│ └───────────────────────────┘ │ …대화… 인용 [1][2]     │
│ (스켈레톤 / 빈 상태 안내)        │ [질문 입력        ][→] │
└───────────────────────────────┴──────────────────────┘
```

**관심 연구 영역**: 좌 — 대분류 아코디언 > 중분류 > 키워드 칩(다중 선택). 우 — 선택된 키워드 목록(가중치 높음/보통/낮음), 자유 입력 텍스트 영역 + [키워드 추천] → 후보 칩(동의어·상위·하위·관련, 채택/제외). 상단 — 세트 선택·저장·새 세트.

**문헌 추천**: 필터 바(세트, 기간, 소스, 정렬) + 카드 목록(홈과 같은 카드 + 저자·DOI·점수 내역) + 수집 진행 표시. 카드에서 [Figure·데이터 추출] 진입.

**할 일·일정**: 좌 — 할 일 목록(우선순위·마감·프로젝트 필터, 인라인 추가) + "노트에서 찾은 후보" 섹션. 우 — 오늘/다가오는 일정, Google 미연결 시 연결 안내.

**연구 노트**: 2단 내부 패널(프로젝트 목록 | 내용). 프로젝트 내 세로 섹션 전환: 개요(상태·기간·마일스톤·키워드) / 노트(마크다운 편집+미리보기, 구조화 필드, 첨부) / 파일(버전 목록, 비교) / 타임라인(세로 시간축, 종류 필터, 클릭 시 상세 패널) / AI Q&A(프로젝트 범위 고정 RagChat).

**안전물질·법령**: 검색창(물질명/CAS) → MSDS 카드(GHS, 취급·보관, 응급조치, 노출 방지, 원문 링크, 조회일, "최신 여부는 원문에서 확인" 안내) · MSDS PDF 업로드. 법령 검색 → 조문·시행일·개정 이력·원문 링크, [AI 해설](고지 포함).

**Figure·데이터 추출**: 좌 — PDF 페이지 썸네일/Figure 목록(번호·캡션). 우 — 파라미터 표(이름·값·단위·출처·상태[확인 필요/검증됨], 인라인 수정) + [CSV] [XLSX]. 그래프 판독 옵션 토글 + 정확도 한계 문구.

**설정**: LLM 공급자·API 키, 임베딩, **외부 전송 현황**(어떤 데이터가 어느 공급자로 가는지 표), 민감 파일 로컬 전용 옵션, Google 계정 연결, 외부 API 키(KOSHA, 법령, Semantic Scholar 등), 선호 프로필 보기·수정·초기화, 추천 지표(좋아요 비율 추이), 언어.

## 8. 구현 단계 (각 단계 종료 시 실행 방법 + 데모 데이터 제공)

1. 사이드바·레이아웃·홈 뼈대·색상 토큰 (+ 백엔드 골격, DB, CI)
2. 관심 연구 영역(사전 JSON, 자유 입력 키워드 추천)
3. 문헌 수집·LLM 요약·피드백·추천 정교화
4. 프로젝트·노트·파일 버전·타임라인·RAG
5. 할 일 + Google Calendar 연동
6. MSDS·법령 조회
7. Figure·데이터 추출 뷰

## 9. 진행 중 사용자 확인이 필요한 시점

- 외부 LLM으로 연구 데이터를 처음 전송하게 되는 설정 변경(앱 내 확인 대화상자로도 구현)
- 데이터 삭제를 수반하는 마이그레이션
- Google 일정 **생성** 기능(2차 단계) 활성화
