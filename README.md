# PENSIEVE — 연구자용 웹 애플리케이션

관심 연구 영역의 최신 문헌을 추천받고, 프로젝트 단위로 연구 노트와 첨부 파일을 관리하며, 그 기록에 근거해 AI에게 질문하는 웹앱입니다. 할 일·일정(Google Calendar), 물질 물성·상평형도와 반응 열역학 계산, 안전물질(MSDS)·법령 참고, PDF의 Figure·데이터 추출 기능을 포함합니다. UI는 한국어 기본이며 i18n 구조를 갖추고 있습니다.

- Frontend: React + TypeScript + Vite, CSS 변수 기반 디자인 토큰 (`frontend/src/styles/tokens.css`)
- Backend: Python FastAPI + SQLAlchemy, 작업 큐(스레드 풀 + APScheduler)
- 설계 문서: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

## 1. 빠른 시작 (로컬)

필요: Python 3.11+, Node.js 20+

```bash
cd backend
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/seed_demo.py        # (선택) 데모 데이터
.venv/bin/uvicorn app.main:app --reload --port 8000
```

다른 터미널에서:

```bash
cd frontend
npm install
npm run dev
```

브라우저에서 <http://localhost:5173> 을 엽니다. (Windows에서는 `.venv/bin/` 대신 `.venv\Scripts\`)

API 키가 하나도 없어도 앱은 동작합니다. LLM이 없으면 요약·LLM 키워드 추천·답변 생성만 꺼지고, 검색·수치 계산·발췌 답변·사전 기반 키워드 추천은 그대로 동작합니다.

### Docker

```bash
docker compose up --build
```

<http://localhost:8000> 으로 접속합니다. 데이터는 `pensieve-data` 볼륨에 저장됩니다. 데모 데이터는 다음으로 넣습니다.

```bash
docker compose exec app python scripts/seed_demo.py
```

> 로그인 기능이 없는 단일 사용자 앱입니다. 포트를 외부에 공개하지 마세요(compose 기본값은 127.0.0.1 바인딩).

## 2. 데모 데이터

`scripts/seed_demo.py` 는 가상의 프로젝트 3개(그중 1개는 "민감" 프로젝트), 노트 8개, 버전이 있는 파일(CSV·코드·PDF·XLSX), 할 일, 관심 영역 세트 2개, 문헌 12건을 넣습니다. 문헌은 모두 `[데모]` 표시가 붙은 가상의 예시이며 실제 논문·DOI가 아닙니다. 이미 프로젝트가 있으면 아무것도 넣지 않습니다.

단계별로 확인할 수 있는 것:

| 단계 | 화면 | 데모로 해볼 것 |
|---|---|---|
| (1) 레이아웃·홈 | 홈 | 사이드바 접기/펼치기, 세 영역(문헌·오늘 할 일/일정·RAG) |
| (2) 관심 영역 | 관심 연구 영역 | 사전에서 키워드 선택, 가중치 변경, 연구 설명으로 키워드 추천, 세트 전환 |
| (3) 문헌 추천 | 홈, 문헌 추천 | 좋아요/관심없음(사유 태그), "추천된 이유", 설정 > 추천 선호 프로필 |
| (4) 노트·RAG | 연구 노트 | 노트 편집, 같은 이름 파일 다시 올리기(버전), 타임라인에서 버전 비교, "A 조건의 평균 수율은?", "지난달 스크리닝 실험의 조건은?" |
| (5) 할 일·일정 | 할 일 · 일정 | 할 일 추가, "노트에서 찾은 할 일 후보" 채택 |
| 물질·반응 | 물질 및 반응 정보 | "물" 조회 → 상평형도에서 −10 °C·1 bar 판정(고체), 그래프 클릭으로 조건 지정 / 반응정보의 예시(메탄올 합성, 하버 공정 등) 계산 → 노트로 저장 |
| (6) MSDS·법령 | 안전물질 · 법령 | MSDS PDF 업로드 구조화(키 불필요), 키 입력 후 KOSHA·법령 검색 |
| (7) Figure 추출 | 문헌 추천 > Figure · 데이터 추출 | PDF 업로드 → Figure 목록·파라미터 표 → 검증/수정 → CSV/XLSX |

## 3. 환경 설정

`.env.example` 을 `.env` 로 복사해 저장소 루트 또는 `backend/` 에 둡니다. 대부분의 값은 **설정 화면**에서도 입력할 수 있으며, 화면에서 입력한 비밀 값은 Fernet으로 암호화되어 DB에 저장됩니다(DB 값이 `.env` 보다 우선).

| 변수 | 설명 |
|---|---|
| `PENSIEVE_SECRET_KEY` | 암호화 마스터 키. 비우면 `backend/data/.secret_key` 에 자동 생성(권한 600). 운영 환경에서는 환경 변수로 지정하고 백업하세요 — 잃어버리면 저장된 키·토큰을 복호화할 수 없습니다. |
| `DATABASE_URL` | 비우면 SQLite. PostgreSQL은 `postgresql+psycopg://…` 와 `pip install "psycopg[binary]"` |
| `LLM_PROVIDER` | `auto`(기본): 입력된 API 키가 있으면 그 공급자, 없으면 로컬 Ollama |
| `EMBEDDING_PROVIDER` | `hash`(기본, 내장) / `sentence-transformers` / `ollama` / `openai` |
| `STORAGE_BACKEND` | `local`(기본) / `s3` (`pip install boto3`) |
| `LITERATURE_SOURCES` | 문헌 소스와 우선순위 |
| `DAILY_COLLECT_HOUR` | 문헌 일일 수집 시각 |

추천 점수 가중치는 `backend/app/data/scoring_weights.yaml`, 키워드 사전은 `backend/app/data/keyword_dictionary.json` 에서 편집합니다(서버 재시작 후 적용).

## 4. API 키 발급 방법

### LLM
"개인 구독"이 ChatGPT Plus·Claude Pro 같은 **채팅 구독**이라면 API 사용 권한이 포함되어 있지 않습니다. 아래 콘솔에서 API 키를 따로 발급해야 하며 사용량에 따라 과금됩니다.

- **Anthropic (Claude)**: <https://console.anthropic.com> → API Keys → Create Key → `ANTHROPIC_API_KEY`
- **OpenAI**: <https://platform.openai.com/api-keys> → `OPENAI_API_KEY`
- **Google Gemini**: <https://aistudio.google.com/apikey> → `GEMINI_API_KEY`
- **로컬 (Ollama)**: <https://ollama.com> 설치 후 `ollama pull llama3.1`. 키가 필요 없고 데이터가 외부로 나가지 않습니다.

외부 LLM 키를 설정 화면에서 저장할 때는 어떤 데이터가 전송되는지 확인 대화상자가 뜹니다. 전송 내역은 설정 > "데이터 프라이버시" 표에 항상 표시됩니다.

### 로컬 임베딩 모델 (선택)
```bash
pip install sentence-transformers
```
`EMBEDDING_PROVIDER=sentence-transformers` (기본 모델 `intfloat/multilingual-e5-small`) 로 바꾼 뒤 설정 화면에서 "색인 다시 만들기"를 누릅니다.

### Google Calendar (개인 Gmail 계정)
1. <https://console.cloud.google.com> 에서 프로젝트를 만들고 **Google Calendar API** 를 사용 설정합니다(Google Tasks를 쓰려면 Tasks API도).
2. "OAuth 동의 화면"을 만들고(사용자 유형: 외부), 테스트 사용자에 본인 Gmail 주소를 추가합니다.
3. "사용자 인증 정보" → "OAuth 클라이언트 ID" → 유형 **웹 애플리케이션**, 승인된 리디렉션 URI에 `http://localhost:8000/api/v1/auth/google/callback` 을 추가합니다.
4. 클라이언트 ID와 보안 비밀을 `.env` 또는 설정 화면에 입력하고, 설정 > "Google 계정 연결"을 누릅니다.

요청 권한은 `calendar.readonly`(읽기 전용)와 이메일 주소 확인뿐입니다. "테스트" 상태의 OAuth 앱은 refresh token이 7일 뒤 만료되어 다시 연결해야 합니다. 일정 **생성**은 아직 구현하지 않았습니다(2차 단계, 사용자 확인 후 등록 방식 예정).

### MSDS · 법령
- **KOSHA MSDS**: 공공데이터포털(<https://www.data.go.kr>)에서 "한국산업안전보건공단 물질안전보건자료(MSDS)" 활용 신청 → 일반 인증키(Decoding) → `KOSHA_API_KEY`
- **국가법령정보센터**: <https://open.law.go.kr> 에서 Open API 활용 신청 → 인증값(OC, 보통 이메일 ID) → `LAW_OC`

### 문헌 소스 (모두 선택)
OpenAlex·Crossref·arXiv·PubMed는 키 없이 동작합니다. `CONTACT_EMAIL` 을 넣으면 OpenAlex/Crossref의 polite pool을 사용합니다(이 주소가 해당 서비스로 전송됩니다). Semantic Scholar 키(<https://www.semanticscholar.org/product/api>)와 NCBI 키(<https://www.ncbi.nlm.nih.gov/account/settings/>)는 호출 한도를 높여 줍니다. 어댑터는 소스별 최소 호출 간격(arXiv 3초, PubMed 0.4초 등)을 지킵니다.

## 5. 물질 및 반응 정보

사이드바의 **물질 및 반응 정보**에는 두 화면이 있습니다. API 키 없이 오픈소스 라이브러리(`thermo`, `chemicals`, `CoolProp`(MIT), `Cantera` 3.2(BSD-3)와 내장 GRI-Mech 3.0)로 동작하며, `pip install -r requirements.txt` 에 포함되어 있습니다. 라이브러리가 없으면 해당 기능만 설치 안내를 보여주고 나머지 기능은 그대로 동작합니다.

**물질정보** — 한국어 이름(`backend/app/data/substance_aliases_ko.json`, 편집 가능), 영문 이름, CAS 번호, 화학식으로 검색합니다.
- 녹는점·끓는점·삼중점·임계점·이심인자·융해열·증발열, 상별 표준생성엔탈피(ΔHf°)와 표준엔트로피(S°)
- 압력–온도 상평형도(압력 로그 눈금): 증발·승화·융해 곡선, 삼중점, 임계점. 온도·압력을 입력하거나 그래프를 클릭하면 그 조건의 평형 상(고체/액체/기체/초임계)을 판정합니다.
- 곡선 출처: CoolProp 지원 물질(137종)은 상태방정식 값, 그 외는 `thermo` 상관식. 데이터가 없는 구간은 클라우지우스–클라페이론(승화)·클라페이론(융해, 고체 몰부피는 Goodman 추정식)으로 추정하며 **점선과 "추정" 표시**로 구분합니다.

**반응정보** — 반응물·생성물, 계수, 상(g/l/s), 온도·압력을 넣으면 계산합니다. 열역학 데이터 출처를 고를 수 있습니다.

| 출처 | 범위 | 특징 |
|---|---|---|
| thermo · chemicals (기본) | 약 7만 종, 기체·액체·고체 | 문헌값 직접 입력 가능 |
| Cantera GRI-Mech 3.0 | C·H·O·N 연소 화학종 53종, **기체만** | NASA 7계수 다항식(1 atm 기준 → 1 bar로 변환), 라디칼(OH, CH3 등) 포함, **평형 조성 계산** |

GRI-Mech 3.0을 고르면 목록에 없는 물질은 다른 데이터로 대신하지 않고 "GRI-Mech 3.0에 없는 물질입니다"라고 알려주며, 액체·고체도 계산하지 않습니다. 평형 조성은 반응물을 계수만큼(mol) 넣고 입력한 온도·전체 압력에서 Cantera로 구한 이상기체 평형이며, "반응식의 물질만" 또는 "GRI-Mech 53종 전체(부반응 포함)"를 고를 수 있습니다. 53종 전체를 허용하면 반응 속도상 생기지 않는 부산물(예: 메탄올 합성 조건의 메탄)이 열역학적으로 우세하게 나올 수 있습니다. 물질정보 화면에도 GRI-Mech 3.0 포함 여부와 기체 열역학 표가 표시되며, 라디칼은 GRI 이름(OH, CH3, CH2(S) …)으로 조회합니다.
- 298.15 K, 1 bar 표준값(ΔH°, ΔS°, ΔG°)과, 열용량 상관식을 적분해 보정한 반응 온도의 ΔH, ΔS°, ΔG°, 평형상수 K
- 압력 효과: 기체는 이상기체로 보고 ΔG = ΔG° + RT ln Q 로 보정합니다(분압을 비우면 각 기체가 전체 압력에 있다고 봄). 고체·액체의 압력 효과는 무시합니다.
- 온도에 따른 ΔG 그래프와 ΔG° = 0 이 되는 온도, 원소 수지 검사와 계수 자동 맞추기, 결과를 연구 노트로 저장(AI Q&A 근거로 사용됨)
- 데이터베이스에 값이 없거나 의심스러운 값(예: 비정상적으로 작은 엔트로피)은 계산을 막고 알려주며, 행마다 "직접 입력"으로 문헌값(ΔHf°, S°, 상수 Cp)과 분압을 넣을 수 있습니다.

검증: 메탄올 합성 ΔG°(298 K) 3.8 kJ/mol(문헌 3.5), 메탄 연소 ΔH° −890.6 kJ/mol(문헌 −890.3, 기체 물 기준 −802.6/문헌 −802.3), 하버 공정 ΔG°=0 온도 453 K(문헌 약 460 K), 물의 증발 ΔG°(373.12 K) ≈ 0, 물·CO2 상 판정을 `tests/test_materials.py` 에서, GRI-Mech 3.0 값과 thermo 값의 일치, Cantera 평형 조성에서 구한 K와 ΔG°로 구한 K의 일치(log₁₀K 0.01 이내), 메탄올 합성 평형 CO2 전환율(250 °C, 50 bar, 21 %)을 `tests/test_gri.py` 에서 확인합니다.

한계:
- 데이터는 라이브러리에 내장된 문헌 데이터(주로 CRC Handbook 등)이며, 연구에 쓸 때는 원 데이터와 대조하세요.
- 열용량 상관식의 적용 범위 밖은 경계값의 열용량을 상수로 두고 계산하며 결과에 "외삽"으로 표시합니다.
- 순수 물질·이상기체 기준입니다. 혼합물의 상평형, 비이상성(퓨가시티), 반응 속도는 다루지 않습니다. 예를 들어 하버 공정(450 °C, 200 bar)의 이상기체 평형 NH3 몰분율은 0.25로, 실측 평형(약 0.35)보다 낮습니다.
- 이온은 지원하지 않습니다. "OH"를 thermo 출처로 입력하면 수산화 이온(HO⁻)으로 인식되므로 계산을 막고, 라디칼이면 GRI-Mech 3.0을 쓰도록 안내합니다.
- 라이브러리의 물질 정보 중 일부는 오류가 있을 수 있습니다(예: 사산화삼철 CAS 1317-61-9의 화학식이 `Fe3H8O4`로 등록됨). 결과 화면에 화학식과 CAS를 항상 표시하니 확인하세요.

## 6. 테스트

```bash
cd backend
.venv/bin/python -m pytest -q
```

- `tests/test_unit.py` — 날짜 해석, 검색, 버전·중복 감지, 버전 비교, 암호화, 어댑터 파싱·병합, 안전 가드, MSDS·법령 파서, 추출 규칙
- `tests/test_scoring.py` — 추천 점수 함수
- `tests/test_feedback_simulation.py` — 가상 사용자의 피드백이 쌓일수록 상위 N 정밀도가 오르는지
- `tests/test_rag_eval.py` + `tests/rag_eval/evalset.jsonl` — RAG 평가셋 58문항(정돈된 질문 22, 구어체 질문 14, 날짜 6, 수치 7, 근거 없음 9)
- `tests/test_api.py` — API 통합 흐름
- `tests/test_materials.py` — 상평형도·상 판정·반응 열역학(문헌값 비교)·물질/반응 API
- `tests/test_gri.py` — Cantera GRI-Mech 3.0: 없는 물질 거부, 표준 상태 변환, 평형 조성 교차 검증

평가셋 결과만 보려면:

```bash
.venv/bin/python -m tests.rag_eval.run_eval
```

## 7. 보안 · 프라이버시

- API 키와 OAuth 토큰은 암호화 저장, 화면에는 마스킹(끝 4자리)만 표시, HTTP 요청 로그는 꺼 두었습니다.
- "민감"으로 표시한 프로젝트·파일은 로컬 임베딩·로컬 LLM으로만 처리합니다. 민감 프로젝트 범위의 질문은 질문 문장도 외부 LLM으로 보내지 않습니다.
- 안전 기능은 조회·참고 전용입니다. 위험 물질의 합성·제조·무기화 절차 요청은 LLM에 넘기지 않고 거절하며, 법령 해설에는 "참고용이며 법률 자문이 아님" 고지가 항상 붙습니다.
- 업로드 파일 다운로드는 PDF·이미지를 제외하고 항상 첨부(attachment)로 내려줍니다.

## 8. 설계안 대비 변경 사항과 이유

| 항목 | 설계안 | 구현 | 이유 |
|---|---|---|---|
| 일정 연동 | Outlook (Microsoft Graph) | Google Calendar | 사용자 결정 |
| 키워드 검색 | SQLite FTS5 / tsvector | 파이썬 BM25 (어절 + 문자 2-gram) | FTS5 기본 토크나이저는 조사가 붙은 한국어("수율은")를 "수율"로 찾지 못함. DB 종류와 무관하게 같은 결과 |
| 벡터 검색 | pgvector | 임베딩을 BLOB으로 저장하고 메모리에서 코사인 계산 | 개인 규모에서 충분하고 SQLite/PostgreSQL 공통. pgvector 인덱스는 아직 미구현 |
| 기본 임베딩 | sentence-transformers | 내장 해시 임베딩(기본) + sentence-transformers(선택) | torch 설치(수 GB)·모델 다운로드 없이 바로 실행되게 함. 의미 검색 품질은 학습 모델이 더 좋음 |
| 마이그레이션 | Alembic | `create_all` | 초기 단계라 스키마 변경 이력이 없음. 스키마가 바뀌기 시작하면 도입 필요 |
| RAG 응답 | SSE 스트리밍 | 일반 JSON 응답 | 구현 단순화 |
| 데이터 로딩 | TanStack Query | 작은 자체 훅(`useApi`) | 의존성 축소 |
| i18n | 키 기반 리소스 | 한국어 문장을 키로 쓰는 gettext 방식 | 번역 파일에 `"한국어": "번역"` 만 추가하면 됨. 영어는 메뉴·공통 문구만 번역됨 |
| 추천 목록 | 저장 테이블 | 요청 시 계산 | 피드백이 바로 순위에 반영되고 상태 불일치가 없음 |

## 9. 알려진 한계 (검증 범위)

개발 환경에서 외부 네트워크가 차단되어 있어 아래 항목은 **실제 서비스에 연결해 확인하지 못했습니다.** 응답 파싱은 문서화된 형식의 예시 데이터로 테스트했습니다.

- 문헌 소스 5종(OpenAlex, arXiv, PubMed, Crossref, Semantic Scholar)의 실시간 수집
- KOSHA MSDS Open API, 국가법령정보센터 Open API (엔드포인트·필드명이 실제와 다르면 `backend/app/services/safety.py` 의 파서를 고쳐야 합니다)
- Google OAuth 로그인과 Calendar/Tasks 조회
- 외부 LLM(Anthropic·OpenAI·Gemini)과 Ollama 호출 — 테스트는 가짜 LLM으로 수행
- PostgreSQL, S3 스토리지, Docker 이미지 빌드

그 밖의 한계:
- 법령 "개정 이력"은 상세 응답에 포함된 개정문·제개정 이유만 보여주고, 전체 연혁은 원문 링크로 안내합니다.
- MSDS PDF 구조화와 파라미터 추출은 규칙 기반입니다. 스캔본(텍스트 없는 PDF)은 인식하지 못합니다.
- 그래프 이미지 수치 판독은 Anthropic 모델에서만 동작하며 결과는 항상 "확인 필요"입니다.
- RAG는 파일의 최신 버전만 색인합니다(이전 버전은 보존·비교 가능).
- 스캔본 PDF처럼 텍스트가 없는 파일은 색인되지 않습니다. 파일 목록에 "색인 0" 표시가 뜨면 AI Q&A에서 찾을 수 없는 파일입니다.

### AI Q&A가 "기록에서 찾을 수 없습니다"라고 답할 때
1. 답변 아래 "가장 가까운 기록"이 뜨면, 검색은 됐지만 질문과 겹치는 낱말이 적어 근거로 채택하지 않은 것입니다. 노트에 쓰인 낱말(예: 물질명, 조건 이름)을 넣어 다시 물어보세요.
2. 아무 기록도 뜨지 않으면 해당 내용이 색인되지 않은 것입니다. 파일 목록의 "색인 0" 표시와 범위(전체/프로젝트) 선택을 확인하세요.
3. 질문에 날짜("3월", "지난달")가 있으면 그 기간에 **작성·업로드된** 기록을 먼저 찾고, 없으면 본문에 그 날짜가 적힌 기록을 찾습니다.
4. LLM이 설정되어 있으면 관련 있어 보이는 기록을 LLM에 넘기고 답할 수 있는지는 LLM이 판단합니다. LLM 호출이 실패하면 답변 아래에 사유가 표시됩니다.
- 다크 모드, 일정 생성, 다중 사용자 로그인은 미구현(2차 목표).
