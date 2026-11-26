# PENSIEVE — 연구자용 웹 애플리케이션

관심 연구 영역의 최신 문헌을 추천받고, 프로젝트 단위로 연구 노트와 첨부 파일을 관리하며, 그 기록에 근거해 AI에게 질문하는 웹앱입니다. 할 일·일정(Google Calendar), 물질 물성·상평형도와 반응 열역학 계산, 안전물질(MSDS)·법령 참고, PDF의 Figure·데이터 추출 기능을 포함합니다. UI는 한국어 기본이며 i18n 구조를 갖추고 있습니다.

- Frontend: React + TypeScript + Vite, CSS 변수 기반 디자인 토큰 (`frontend/src/styles/tokens.css`)
- Backend: Python FastAPI + SQLAlchemy, 작업 큐(스레드 풀 + APScheduler)
- 설계 문서: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

## 1. 설치와 실행

### 준비물 (컴퓨터에 한 번만 설치)

| 프로그램 | 버전 | 받는 곳 |
|---|---|---|
| Python | 3.10 – 3.14 | <https://www.python.org> (Windows: 설치 화면에서 **"Add python.exe to PATH"** 체크) |
| Node.js | 20 이상 (LTS 권장) | <https://nodejs.org> |
| Git | 최신 | <https://git-scm.com> |

### 처음 설치하고 실행하기

```bash
git clone https://github.com/jjkjhjjj93/LabMateAI_Pensieve.git
```

```bash
cd LabMateAI_Pensieve
```

(비공개 저장소이므로 clone할 때 GitHub 계정 인증이 필요합니다. ZIP으로 내려받아 압축을 풀어도 됩니다.)

그다음 운영체제에 맞는 실행 파일 하나만 실행합니다.

- **Windows**: 폴더에서 `start.bat` 을 더블클릭하거나, 명령 프롬프트에서 `start.bat`
- **macOS / Linux**: 터미널에서 `./start.sh`

서버가 준비되면 브라우저가 자동으로 <http://localhost:8000> 을 엽니다(새로고침할 필요 없음). 이미 실행 중일 때 다시 실행하면 브라우저만 열립니다. 종료는 창에서 `Ctrl+C` 또는 창 닫기.

**데모로 먼저 둘러보기** — Windows는 `start_demo.bat` 더블클릭, macOS/Linux는 `./start.sh --demo`. 가상의 프로젝트·노트·파일·문헌이 들어 있는 상태로 열립니다. 데모 데이터는 별도 폴더(`backend/data_demo`)에 저장되어 **실제 연구 데이터(`backend/data`)와 섞이지 않으며**, 데모로 실행 중일 때는 화면 위에 표시가 나옵니다. 데모를 처음 상태로 되돌리려면 앱을 닫고 `backend/data_demo` 폴더를 지운 뒤 다시 실행하세요.

이 실행 파일이 하는 일:

1. `backend/.venv` 에 Python 가상환경을 만듭니다(처음 한 번).
2. `backend/requirements.txt` 의 라이브러리를 **모두** 설치합니다. 처음에는 몇 분 걸립니다.
3. 화면(프런트엔드) 라이브러리를 설치하고 빌드합니다.
4. 서버를 실행하고, 서버가 응답하기 시작하면 브라우저를 엽니다. 화면과 API를 같은 주소(8000번 포트)에서 제공합니다. 8000번을 다른 프로그램이 쓰고 있으면 `set PORT=8010` (macOS/Linux: `PORT=8010 ./start.sh`)처럼 포트를 바꿔 실행하세요.

`requirements.txt` 에 들어 있는 주요 라이브러리 — **따로 설치할 것은 없습니다**:

| 용도 | 라이브러리 |
|---|---|
| 웹 서버·DB | FastAPI, Uvicorn, SQLAlchemy, Pydantic |
| 물질·반응 열역학 (API 키 불필요) | **thermo, chemicals, CoolProp** (+ SciPy, NumPy, pandas) |
| PDF·엑셀·이미지 | PyMuPDF, openpyxl |
| 캘린더 iCal 주소 | icalendar, recurring-ical-events |
| 보안·작업 큐·LLM | cryptography, APScheduler, anthropic, httpx |

### 업데이트하기

```bash
git pull
```

그다음 **처음과 같은 실행 파일**(`start.bat` 또는 `./start.sh`)을 실행하면 됩니다. 새로 추가된 라이브러리가 있으면 자동으로 설치하고, 이미 설치된 것은 건너뛰므로 보통 10초 안팎이면 서버가 뜹니다. 작성한 노트·파일·설정(`backend/data`)은 업데이트해도 그대로 남습니다.

API 키가 하나도 없어도 앱은 동작합니다. LLM이 없으면 요약·LLM 키워드 추천·답변 생성만 꺼지고, 검색·수치 계산·발췌 답변·사전 기반 키워드 추천은 그대로 동작합니다.

### 개발 모드 (코드를 고칠 때)

코드를 고치면서 화면을 바로 확인하려면 백엔드와 프런트엔드를 따로 띄웁니다. 라이브러리 설치는 위 실행 파일로 이미 끝났다고 가정합니다.

```bash
cd backend && .venv/bin/python -m uvicorn app.main:app --reload --port 8000
```

다른 터미널에서:

```bash
cd frontend && npm run dev
```

브라우저에서 <http://localhost:5173> 을 엽니다. (Windows에서는 `.venv/bin/` 대신 `.venv\Scripts\`)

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

`start_demo.bat` / `./start.sh --demo` 는 데모 전용 폴더(`backend/data_demo`)에 가상의 프로젝트 3개(그중 1개는 "민감" 프로젝트), 노트 8개, 버전이 있는 파일(CSV·코드·PDF·XLSX), 할 일, 관심 영역 세트 2개, 문헌 12건을 넣습니다. 문헌은 모두 `[데모]` 표시가 붙은 가상의 예시이며 실제 논문·DOI가 아닙니다. 데모 폴더에 이미 데이터가 있으면 다시 넣지 않습니다. (개발용: `backend/scripts/seed_demo.py` 는 현재 `DATA_DIR` 에 데모 데이터를 넣습니다.)

단계별로 확인할 수 있는 것:

| 단계 | 화면 | 데모로 해볼 것 |
|---|---|---|
| (1) 레이아웃·홈 | 홈 | 사이드바 접기/펼치기, 세 영역(문헌·오늘 할 일/일정·RAG) |
| (2) 관심 영역 | 관심 연구 영역 | 사전에서 키워드 선택, 가중치 변경, 연구 설명으로 키워드 추천, 세트 전환 |
| (3) 문헌 추천 | 홈, 문헌 추천 | 좋아요/관심없음(사유 태그), "추천된 이유", 설정 > 추천 선호 프로필 |
| (4) 노트·RAG | 연구 노트 | 노트 편집, 같은 이름 파일 다시 올리기(버전), 타임라인에서 버전 비교, "A 조건의 평균 수율은?", "지난달 스크리닝 실험의 조건은?" |
| (5) 할 일·일정 | 할 일 · 일정 | 할 일 추가, "노트에서 찾은 할 일 후보" 채택 |
| 물질·반응 | 물질 및 반응 정보 | "물" 조회 → 상평형도에서 −10 °C·1 bar 판정(고체), 그래프 클릭으로 조건 지정 / 반응정보의 예시(메탄올 합성, 하버 공정 등) 계산 → 평형 조성 확인 → 노트로 저장 |
| (6) MSDS·법령 | 안전물질 · 법령 | MSDS PDF 업로드 구조화(키 불필요), 키 입력 후 KOSHA·법령 검색 |
| (7) Figure 추출 | 문헌 추천 > Figure · 데이터 추출 | PDF 업로드 → Figure 목록·파라미터 표 → 검증/수정 → CSV/XLSX (그래프 판독은 설정에서 고른 판독용 모델 사용) |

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
- **고려대학교 API Gateway** (고려대 구성원): 하나의 키로 GPT·Claude·Gemini·Grok·Solar 등 여러 회사의 모델을 쓰고, 사용량만큼 키를 만든 계정의 고려대 크레딧이 차감됩니다.
  1. 고려대학교 AI 플랫폼(베이즈)에 로그인 → 왼쪽 아래 **API Gateway** → **API 키 생성**.
  2. 키를 복사해 PENSIEVE **설정 → LLM → 고려대학교 API Gateway** 의 "고려대 API 키"에 넣고, 공급자를 "고려대학교 API Gateway"(또는 자동)로 고른 뒤 저장합니다. 키는 생성 화면에서 한 번만 보이므로 안전한 곳에도 보관하세요.
  3. 모델은 드롭다운에서 고릅니다. 키를 넣고 "↻"를 누르면 내 계정에서 실제로 쓸 수 있는 목록을 불러옵니다.
  - Base URL 기본값은 `https://api.baze.co/v1/gateway` 입니다(OpenAI 호환). 키는 발급 화면에 표시된 Base URL에서만 동작하므로, 다르면 설정의 "키 발급 방법 · Base URL"에서 바꾸세요. 환경 변수로는 `KU_GATEWAY_API_KEY`, `KU_GATEWAY_MODEL`, `KU_GATEWAY_BASE_URL`.
  - 추론 모델(GPT-5 계열 등)은 출력 한도가 낮으면 빈 응답을 주므로 PENSIEVE는 출력 한도를 16,000 토큰으로 요청합니다. 게이트웨이가 이 한도만큼 크레딧을 미리 예약해 잔액이 부족하다는 응답(402)이 오면, 원래 한도로 한 번 다시 시도합니다.
  - 호출 제한은 회원당 60초에 120건입니다. 조직이 개인정보 마스킹을 쓰면 요청마다 추가 크레딧이 붙을 수 있습니다(게이트웨이 문서 "요금·정책").
  - 같은 키로 임베딩(`text-embedding-3-small` 등)도 쓸 수 있습니다: 설정 → 임베딩 방식 "고려대 API Gateway 임베딩".
  - 참고 문서: <https://docs.factchat.kr/docs/korea-seoul/api-gateway/getting-started/overview>

**모델 선택**: 설정의 각 공급자 모델 칸은 드롭다운입니다. 키가 있으면 공급자에게서 실제 사용 가능한 목록을 받아 오고("↻"로 새로고침), 받지 못하면 기본 목록을 보여줍니다. 목록에 없는 모델은 맨 아래 **직접 입력…** 을 골라 모델 ID를 입력합니다.
- **로컬 (Ollama)**: <https://ollama.com> 설치 후 `ollama pull llama3.1`. 키가 필요 없고 데이터가 외부로 나가지 않습니다.

외부 LLM 키를 설정 화면에서 저장할 때는 어떤 데이터가 전송되는지 확인 대화상자가 뜹니다. 전송 내역은 설정 > "데이터 프라이버시" 표에 항상 표시됩니다.

### 로컬 임베딩 모델 (선택)
```bash
pip install sentence-transformers
```
`EMBEDDING_PROVIDER=sentence-transformers` (기본 모델 `intfloat/multilingual-e5-small`) 로 바꾼 뒤 설정 화면에서 "색인 다시 만들기"를 누릅니다.

### 캘린더 연동 (Google 캘린더 등)

**간편 연결 (권장) — OAuth 클라이언트·API 키 불필요**

1. 컴퓨터 브라우저에서 Google 캘린더를 열고 오른쪽 위 톱니바퀴 → **설정**.
2. 왼쪽 **내 캘린더의 설정**에서 가져올 캘린더(보통 내 이름)를 누릅니다.
3. **캘린더 통합** 항목의 **iCal 형식의 비공개 주소**를 복사합니다(‘공개 주소’가 아님).
4. PENSIEVE **설정 → 캘린더 연동**에 붙여 넣고 "저장하고 연결 확인"을 누릅니다. 여러 캘린더는 한 줄에 하나씩 넣습니다.

- 읽기 전용입니다. 반복 일정, 반복 중 변경·제외된 회차, 종일 일정, 취소된 일정을 처리하며 시각은 설정한 시간대(`TIMEZONE`, 기본 Asia/Seoul)로 표시합니다.
- 비공개 주소를 아는 사람은 누구나 일정을 볼 수 있으므로 앱은 주소를 암호화해 저장하고 화면·로그에 다시 표시하지 않습니다. 유출되었다면 Google 캘린더의 같은 화면에서 **재설정**한 뒤 새 주소를 넣으세요.
- 회사·학교(Google Workspace) 계정은 관리자가 비공개 주소 기능을 꺼 두었을 수 있습니다. 이때는 아래 고급 연결을 쓰거나 관리자에게 문의하세요.
- Outlook(설정 → 캘린더 → 공유 캘린더 → 캘린더 게시의 ICS 링크) 등 iCal(ICS) 구독 주소를 주는 다른 캘린더도 같은 방법으로 넣을 수 있습니다.
- 같은 주소는 5분 동안 다시 내려받지 않습니다(캐시).

**PENSIEVE에서 캘린더 보기 (통합 캘린더)**

- 사이드바 **할 일 · 일정 → 캘린더**(또는 홈 화면 "오늘 일정"의 **캘린더 보기**)에서 월간 달력으로 봅니다.
- 한 달력에 겹쳐 보이는 항목 — 위쪽 버튼으로 종류별로 켜고 끌 수 있습니다(선택은 브라우저에 기억).
  - **Google 캘린더**: 연결한 캘린더의 일정(읽기 전용, 제목을 누르면 Google 캘린더에서 열림)
  - **내 일정**: PENSIEVE에서 직접 추가·수정·삭제하는 일정. PENSIEVE 데이터베이스에만 저장되고 Google 캘린더에는 **기록되지 않습니다**. 종일·여러 날 일정, 장소, 프로젝트 연결, 메모를 넣을 수 있습니다.
  - **할 일 마감**, **마일스톤**(프로젝트), **연구 노트**(작성일, 기본은 꺼짐)
- 날짜를 누르면 오른쪽(좁은 화면에서는 아래)에 그날 항목이 나오고, 날짜를 두 번 누르면 바로 내 일정을 추가합니다.
- Google 캘린더를 연결하지 않아도 PENSIEVE 항목만으로 캘린더를 쓸 수 있습니다. 홈 화면 "오늘 일정"에는 오늘의 내 일정도 함께 나옵니다.

> Google Workspace MCP 서버도 검토했지만, 대표적인 구현(google_workspace_mcp)도 사용자가 만든 OAuth 클라이언트가 필요해 이 부담을 줄여 주지 못했습니다. Google 공식 MCP 서버 목록(2025-12 발표)에는 Calendar가 없습니다.

**고급 — Google 계정 직접 연결 (OAuth, Google Tasks 가져오기가 필요할 때)**

1. <https://console.cloud.google.com> 에서 프로젝트를 만들고 **Google Calendar API** 를 사용 설정합니다(Google Tasks를 쓰려면 Tasks API도).
2. "OAuth 동의 화면"을 만들고(사용자 유형: 외부), 테스트 사용자에 본인 Gmail 주소를 추가합니다.
3. "사용자 인증 정보" → "OAuth 클라이언트 ID" → 유형 **웹 애플리케이션**, 승인된 리디렉션 URI에 `http://localhost:8000/api/v1/auth/google/callback` 을 추가합니다.
4. 클라이언트 ID와 보안 비밀을 설정 → 캘린더 연동 → 고급에 입력하고, "Google 계정 연결"을 누릅니다.

요청 권한은 `calendar.readonly`(읽기 전용)와 이메일 주소 확인뿐입니다. "테스트" 상태의 OAuth 앱은 refresh token이 7일 뒤 만료되어 다시 연결해야 합니다. 두 방식을 함께 쓰면 일정을 합쳐서 보여주고 같은 일정은 한 번만 표시합니다. Google 캘린더에 일정을 **쓰는** 기능은 없습니다(대신 PENSIEVE의 ‘내 일정’을 쓰세요).

### MSDS · 법령
- **KOSHA MSDS**: 공공데이터포털(<https://www.data.go.kr>)에서 "한국산업안전보건공단 물질안전보건자료(MSDS)" 활용 신청 → 일반 인증키(Decoding) → `KOSHA_API_KEY`
- **국가법령정보센터**: <https://open.law.go.kr> 에서 Open API 활용 신청 → 인증값(OC, 보통 이메일 ID) → `LAW_OC`

### 문헌 소스 (모두 선택)
OpenAlex·Crossref·arXiv·PubMed는 키 없이 동작합니다. `CONTACT_EMAIL` 을 넣으면 OpenAlex/Crossref의 polite pool을 사용합니다(이 주소가 해당 서비스로 전송됩니다). Semantic Scholar 키(<https://www.semanticscholar.org/product/api>)와 NCBI 키(<https://www.ncbi.nlm.nih.gov/account/settings/>)는 호출 한도를 높여 줍니다. 어댑터는 소스별 최소 호출 간격(arXiv 3초, PubMed 0.4초 등)을 지킵니다.

## 5. 물질 및 반응 정보

사이드바의 **물질 및 반응 정보**에는 두 화면이 있습니다. API 키 없이 오픈소스 열역학 라이브러리 `thermo`, `chemicals`, `CoolProp`(모두 MIT 라이선스)로 동작하며, 1장의 설치 과정에 포함되어 있습니다. 라이브러리가 없으면 이 화면만 설치 안내를 보여주고 나머지 기능은 그대로 동작합니다.

**물질정보** — 한국어 이름, 영문 이름, CAS 번호, 화학식(시성식 포함)으로 검색합니다.
- 녹는점·끓는점·삼중점·임계점·이심인자·융해열·증발열, 상별 표준생성엔탈피(ΔHf°)와 표준엔트로피(S°)
- 압력–온도 상평형도(압력 로그 눈금): 증발·승화·융해 곡선, 삼중점, 임계점. 온도·압력을 입력하거나 그래프를 클릭하면 그 조건의 평형 상(고체/액체/기체/초임계)을 판정합니다.
- 곡선 출처: CoolProp 지원 물질(137종)은 상태방정식 값, 그 외는 `thermo` 상관식. 데이터가 없는 구간은 클라우지우스–클라페이론(승화)·클라페이론(융해, 고체 몰부피는 Goodman 추정식)으로 추정하며 **점선과 "추정" 표시**로 구분합니다.
- 라디칼·원자 14종(OH, H, O, N, CH3, CH2, HO2, HCO, C2H, NH, NH2, HNO, CN, NCO)은 기체 열역학 데이터로 조회·계산할 수 있습니다.
- 이름 사전: `backend/app/data/substance_aliases_ko.json` (한국어 이름과 C2H5OH 같은 시성식, 편집 가능). 분자식이 같은 이성질체가 있는 물질(예: C2H6O = 에탄올/다이메틸에테르)은 이 사전에 적어 두어야 정확히 찾습니다. 화학식으로 입력했는데 원자 조성이 다른 물질이 검색되면(예: "C2" → 에탄) 그 물질을 쓰지 않고 "찾지 못했습니다"라고 알려줍니다.

**반응정보** — 반응물·생성물, 계수, 상(g/l/s), 온도·압력을 넣으면 계산합니다.
- 298.15 K, 1 bar 표준값(ΔH°, ΔS°, ΔG°)과, 열용량 상관식을 적분해 보정한 반응 온도의 ΔH, ΔS°, ΔG°, 평형상수 K
- 압력 효과: 기체는 이상기체로 보고 ΔG = ΔG° + RT ln Q 로 보정합니다(분압을 비우면 각 기체가 전체 압력에 있다고 봄). 고체·액체의 압력 효과는 무시합니다.
- **평형 조성**: 반응물을 계수만큼(mol) 넣었을 때 이 반응의 평형 몰수·기체 몰분율·전환율. 고체·액체가 있는 반응(예: 석회석 분해)은 "끝까지 진행 / 거의 진행 안 함"으로 판정합니다.
- 온도에 따른 ΔG 그래프와 ΔG° = 0 이 되는 온도, 원소 수지 검사와 계수 자동 맞추기, 결과를 연구 노트로 저장(AI Q&A 근거로 사용됨)
- 데이터베이스에 값이 없거나 의심스러운 값(예: 비정상적으로 작은 엔트로피)은 계산을 막고 알려주며, 행마다 "직접 입력"으로 문헌값(ΔHf°, S°, 상수 Cp)과 분압을 넣을 수 있습니다. 이온은 지원하지 않습니다.

검증(`tests/test_materials.py`): 메탄올 합성 ΔG°(298 K) 3.8 kJ/mol(문헌 3.5), 메탄 연소 ΔH° −890.6 kJ/mol(문헌 −890.3), 하버 공정 ΔG°=0 온도 453 K(문헌 약 460 K), 물의 증발 ΔG°(373.12 K) ≈ 0, 물·CO2 상 판정, 평형 조성(메탄올 합성 250 °C·50 bar CO2 전환율 21 %)이 Cantera로 계산한 값과 일치함을 확인합니다.

> **Cantera·GRI-Mech 3.0을 쓰지 않는 이유**: 비교해 보니 GRI-Mech 3.0(53종 기체)의 안정한 분자 값은 현재 데이터와 생성엔탈피 0.34 kJ/mol, 엔트로피 0.2 J/(mol·K) 이내로 같았고, 라디칼 14종은 이미 현재 데이터에 있으며 일부(OH 등)는 더 최신 값(ATcT)이었습니다. GRI-Mech에만 있는 14종은 CH2OH·C2H5 같은 연소 반응 중간체입니다. 평형 조성도 직접 계산할 수 있어, 의존성을 늘리지 않기로 했습니다. 연소 메커니즘(반응 속도·화염) 계산이 필요해지면 그때 다시 검토합니다.

한계:
- 데이터는 라이브러리에 내장된 문헌 데이터(주로 CRC Handbook, ATcT, JANAF 등)이며, 연구에 쓸 때는 원 데이터와 대조하세요.
- 열용량 상관식의 적용 범위 밖은 경계값의 열용량을 상수로 두고 계산하며 결과에 "외삽"으로 표시합니다.
- 순수 물질·이상기체 기준입니다. 혼합물의 상평형, 비이상성(퓨가시티), 부반응, 반응 속도는 다루지 않습니다. 예를 들어 하버 공정(450 °C, 200 bar)의 이상기체 평형 NH3 몰분율은 0.25로, 실측 평형(약 0.35)보다 낮습니다.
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
- `tests/test_materials.py` — 상평형도·상 판정·반응 열역학(문헌값 비교)·평형 조성·라디칼·화학식 검증·물질/반응 API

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
- Google OAuth 로그인과 Calendar/Tasks 조회, 실제 Google 캘린더의 iCal 비공개 주소 내려받기 (iCal 처리는 Google 형식의 예시 파일로 테스트: `tests/fixtures/google_calendar.ics`)
- 외부 LLM(Anthropic·OpenAI·Gemini)과 Ollama 호출 — 테스트는 가짜 LLM으로 수행
- PostgreSQL, S3 스토리지, Docker 이미지 빌드

그 밖의 한계:
- 법령 "개정 이력"은 상세 응답에 포함된 개정문·제개정 이유만 보여주고, 전체 연혁은 원문 링크로 안내합니다.
- MSDS PDF 구조화와 파라미터 추출은 규칙 기반입니다. 스캔본(텍스트 없는 PDF)은 인식하지 못합니다.
- 그래프 이미지 수치 판독(선택)은 **설정 → LLM → 그래프 판독용 모델**에서 고른 모델로 합니다(기본값: 기본 LLM과 같음). Anthropic·OpenAI·Gemini·고려대 API Gateway·Ollama 모두 페이지 이미지를 보낼 수 있으며, 이미지 입력 지원 여부와 정확도는 모델마다 다르므로 사용자가 고릅니다. 지원하지 않는 모델이면 판독 결과가 비거나 실패하고 그 이유가 추출 결과 화면에 표시됩니다. 판독값은 항상 "확인 필요"로 표시됩니다.
- RAG는 파일의 최신 버전만 색인합니다(이전 버전은 보존·비교 가능).
- 스캔본 PDF처럼 텍스트가 없는 파일은 색인되지 않습니다. 파일 목록에 "색인 0" 표시가 뜨면 AI Q&A에서 찾을 수 없는 파일입니다.

### AI Q&A가 "기록에서 찾을 수 없습니다"라고 답할 때
1. 답변 아래 "가장 가까운 기록"이 뜨면, 검색은 됐지만 질문과 겹치는 낱말이 적어 근거로 채택하지 않은 것입니다. 노트에 쓰인 낱말(예: 물질명, 조건 이름)을 넣어 다시 물어보세요.
2. 아무 기록도 뜨지 않으면 해당 내용이 색인되지 않은 것입니다. 파일 목록의 "색인 0" 표시와 범위(전체/프로젝트) 선택을 확인하세요.
3. 질문에 날짜("3월", "지난달")가 있으면 그 기간에 **작성·업로드된** 기록을 먼저 찾고, 없으면 본문에 그 날짜가 적힌 기록을 찾습니다.
4. LLM이 설정되어 있으면 관련 있어 보이는 기록을 LLM에 넘기고 답할 수 있는지는 LLM이 판단합니다. LLM 호출이 실패하면 답변 아래에 사유가 표시됩니다.
- 다크 모드, 일정 생성, 다중 사용자 로그인은 미구현(2차 목표).
