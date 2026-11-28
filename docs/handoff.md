# Finiy 개발 인수인계

갱신일: 2026-11-28

이 문서는 Codex와 Claude Code가 같은 로컬 프로젝트를 번갈아 작업하기 위한 진행 기록이다. 공통 규칙은 `AGENTS.md`를 따른다. 여기에 적힌 상태는 다음 작업 전에 실제 파일과 Git 상태로 다시 확인한다.

## 후속 작업 목록 (사용자 요청, 구체화 전)

설계·구현 승인이 아니다. 착수할 때 세부 사항을 제시하고 확인받는다.

- **종목당 추천 비중 상한** (2026-11-28 사용자 요청): 사용자가 정하는 기존 비중 상한과 별개로 앱이 종목별 추천 상한을 제시하는 기능. 기준·계산 방식·표시 위치는 사용자가 나중에 구체화한다.

## 구조 변경 (2026-11-28, 사용자 승인)

- `backend/app/agent/gemini.py` → `backend/app/providers/gemini.py`. 외부 서비스에 요청하는 코드를 `providers/`에 모으는 기준에 맞췄다. import 경로만 바뀌었고 동작 변경은 없다.
- 조회용 함수 4개(`held_tickers`, `limits_json`, `report_payload`, `news_payload`)를 `api/market.py`·`api/limits.py`에서 새 `services/overview.py`로 옮겼다. 인자는 `Settings` 대신 DB 경로. 이제 `tools/`는 `api/`를 import하지 않고, api 라우터끼리 도우미 함수를 빌려 쓰지 않는다. 응답 형식·동작 변경 없음, 테스트 254개·Ruff 통과.
- 계층 규칙: `api/` → `tools/`·`agent/` → `services/` 순으로만 import한다. `services/`는 `api`·`agent`·`tools`·`config`를 import하지 않는다.

## 진행 중: 로컬 MVP 1차 자동 개발 (Claude Code, 2026-11-27)

사용자가 Goal 「Finiy 로컬 MVP 1차 자동 개발」을 승인했다. 자율 진행 범위와 중단 조건은 `AGENTS.md`의 '이번 Goal 한정 자율 진행 범위'를 따른다. 이 절은 단계마다 갱신한다. 중단되면 여기 적힌 '다음 작업'부터 재개한다.

| 단계 | 내용 | 상태 |
|---|---|---|
| ① | 현재 코드·문서·테스트 확인 (86 passed, Ruff 통과 재확인) | 완료 |
| ② | Git 제외 점검, AGENTS.md 반영, 초기 커밋. 사용자 요청으로 비공개 GitHub `Suby-24/Finiy` 생성·초기 push(민감정보 점검, noreply 작성자) | 완료 |
| ③ | CSV 가져오기·미리보기·확인 후 저장 (`services/csv_import.py`, `schemas/csv_import.py`, `services/tickers.py`, 테스트 18개 추가 → 104 passed) | 완료 |
| ④ | 가격 캐시(`services/market_cache.py`, 별도 `market_cache.sqlite3`)·수동 입력·명시적 갱신(`services/prices.py`)·Massive 어댑터(`providers/massive.py`). 고정 응답 테스트만, 실제 호출 미검증(승인·키 대기) → 122 passed | 코드 완료, 실연동 보류 |
| ⑤ | 저장 잔고 평가·집중도·비중 상한(`services/portfolio_report.py`, `schemas/report.py`) → 134 passed | 완료 |
| ⑥ | 뉴스 수집·중복 제거·캐시(`services/news.py`, Massive `/v2/reference/news` 어댑터). 고정 응답 테스트만, 실제 호출 보류 → 147 passed | 코드 완료, 실연동 보류 |
| ⑦ | 로컬 CLI(`app/cli.py`)·README·architecture·AGENTS·인수인계 갱신 → 153 passed, Ruff 통과 | 완료 |

사용자 추가 지시: 외부 연결·계정 연동은 사전 확인, 무응답 시 보류하고 로컬 작업 우선. 이후 push도 승인 시에만.

공급자 선정(공식 문서, 2026-11-27): Massive(구 Polygon.io) Stocks Basic 무료 — 5회/분, EOD, 2년, 개인·비전문 용도, 재배포 금지. `/v2/aggs/ticker/{T}/prev`, `/v2/reference/news`. 키 필요(`MASSIVE_API_KEY`). Alpha Vantage NEWS_SENTIMENT는 유료, Tiingo는 가격 무료(1000회/일)이나 뉴스 무료 여부 미확인, Finnhub·Stooq 문서는 본문 확인 실패. BASE_URL `https://api.massive.com`은 미검증.

⑤ 집중도 정의(AI 선택, 사용자 검토 필요): 상위 3개 비중·최대 비중은 현금 포함 총자산 기준(기존 weight_pct), HHI는 종목만의 평가액 비중(%)의 제곱합 0~10000(소수 2자리 ROUND_HALF_UP), 유효 종목 수=10000/HHI. 상한은 반올림된 weight_pct > 상한이면 초과(같으면 이내), 상한·기본값 모두 없으면 not_set. 가격 기준일이 섞이면 mixed_price_dates, valuation.as_of는 가장 이른 가격일.

⑥ 뉴스: 기본 7일(1~30일), 캐시 TTL 6시간·창이 더 길면 재조회, force로 강제 갱신, provider=None이면 캐시만. 중복은 공급자 id·정규화 URL(utm 제거)·정규화 제목으로 제거하고 설명 있는 항목 우선. content_scope로 제목만/제목+제공 요약 구분. 원문은 가져오지 않음. 단일 페이지(limit 100)만 조회.

## 1차 자동 개발 결과 요약

- 완료: ①~⑦ 로컬 범위. 전체 Goal은 미완료다. 실제 가격·뉴스 연동 검증이 남았다.
- 검증: `.venv/bin/python -m pytest -p no:cacheprovider backend/tests`에서 153개 통과(기존 86 + 신규 67). Ruff check와 format check 통과. 모두 합성 데이터와 임시 DB만 사용했다.
- 미검증: Massive 실제 호출(BASE_URL·응답 형식·인증 헤더·`/prev` 타임스탬프 해석), 실제 TCP 서버, 실제 개인 DB. 실제 자산 DB는 만들지 않았다.
- 사용자 조치: (1) Massive 실제 호출 진행 여부 승인 (2) 승인하면 무료 키를 직접 발급하고 `MASSIVE_API_KEY`로 지정 (3) 2026-11-27 사용자 승인으로 `6469604`까지 push 완료. 이후 push도 승인 시에만 한다.
- 검토 요청(AI 선택 사항): 집중도 정의(HHI·상위 3개), 뉴스 캐시 TTL 6시간, 가격 선택 규칙(최신 거래일 → 최신 기록), 상한 비교(반올림 비중 > 상한), CSV 10종목 초과 시 경고만 표시.
- 남은 문제: 미리보기와 저장 사이의 잔고 변경 검사가 저장 트랜잭션 밖에서 이뤄진다(1인 로컬 사용 전제). 뉴스는 최대 100건 한 페이지만 조회한다. `.env` 자동 로딩은 없다.

다음 작업: 사용자 승인 후 Massive 실제 호출 1회 검증(티커 1개). 승인이 없으면 로컬 범위 보강만 한다. 실제 API 호출·키 발급은 사용자 승인 대기.

## 로컬 화면 디자인 시안 (2026-11-27)

사용자 요청: "로컬 화면 웹 페이지 디자인 먼저, 기능은 아직 구현 안 돼도 큰 틀만". 질문으로 확정한 사항은 `frontend/README.md`에 있다(React+TS+Vite, 일반 CSS 변수, Recharts, 왼쪽 사이드바·밝은 테마, 화면 4개, 한국어·$1,234.56·40.00%, Node 22 LTS 설치 승인).

- 구현: 사이드바 레이아웃과 대시보드·잔고/CSV·가격/뉴스·채팅 시안. 합성 데이터, 버튼 비활성, 백엔드 미연결.
- 의존성: react 18.3.1, react-dom 18.3.1, recharts 2.15.4, vite 8.4.0, @vitejs/plugin-react 6.3.0, typescript 5.9.3. `npm audit` 0건(초기 vite 5·react-router 조합의 취약점 때문에 vite를 올리고 라우터를 제거함).
- 검증: `tsc -b`, `vite build` 통과. 브라우저(1440px)에서 화면 4개 렌더링과 콘솔 오류 없음 확인. 다크 모드·모바일 세부 확인은 하지 않았다.
- 2차 질문으로 세부 디자인을 확정해 반영했다(`frontend/README.md`의 '세부 디자인 결정'). 평가손익률 계산 규칙을 사용자가 승인했으며, 백엔드 추가는 화면 연결 단계에서 한다.
- 3차 질문으로 다크 모드(자동+수동), 데스크톱 중심, 인디고 강조색, Pretendard 글꼴, 가격 변동·갱신 기록을 확정·반영했다. 밝은/어두운 테마, 수동 전환, 글꼴 로딩을 브라우저에서 확인했다.
- 화면용 API 설계안 `docs/screen-api-draft.md` 작성. 결정 4개(상한 DB 저장+확인, 갱신 작업+진행률, Host·Origin 검사만, 명령 하나+데모 모드)는 사용자가 답했고, 구현 승인은 대기 중이다.
- 사용자가 구현을 승인했다("Yes, implement"). 8단계를 모두 구현·커밋했다.
  - 백엔드: `app/config.py`, `app/api/*`, `services/limits_store.py`, `app/demo.py`. `csv_import`에 직접 편집 미리보기, `portfolio_report`에 평가손익률, `market_cache`에 직전 가격·갱신 기록, `prices`·`news`에 진행률 콜백 추가.
  - 프런트: `src/api/*`, 페이지 4개를 API에 연결, `src/mock/data.ts` 삭제. `scripts/dev.sh`, Vite `/api` 프록시.
  - 검증: 백엔드 테스트 208개 통과, Ruff check·format 통과. 프런트 `tsc`·빌드·`npm audit` 0건. 데모 모드로 실제 서버를 띄워 브라우저에서 잔고 직접 편집→미리보기→확인→저장, 직접 가격 입력, 비중 상한 변경, 외부 갱신 비활성 안내, 외부 Origin 거부(curl)를 확인했다.
  - 미검증: 실제 Massive 호출과 진행률 표시의 실제 동작(가짜 공급자 테스트만), `scripts/dev.sh` 일반 모드로 실제 개인 DB 사용(실제 DB는 만들지 않음), CSV 파일 선택 UI의 브라우저 확인.
  - 알려진 한계: 백엔드 오류 메시지 일부가 영어로 표시된다. 미리보기 도구 환경에서는 `dev.sh`를 직접 실행할 수 없어 셸에서 띄웠다.
- 다음: (1) Massive 실제 호출 승인·키 발급 후 검증 (2) 오류 메시지 한국어화 여부 (3) 도구 계층·오케스트레이터 설계.
- 동시 작업 기록: 화면 API 작업 중 다른 AI가 `README.md`를 소개용으로 다시 쓰고, 설치·실행 내용을 `docs/development.md`로 옮기고, `docs/images/dashboard-mockup.png`(합성 데이터 시안 화면)를 추가했다. Claude Code가 `git add -A`로 커밋해 이 변경이 커밋 `844ff5e`, `0ea91ef`, `cceb8fa`에 섞여 들어갔다. 사용자가 다른 AI 작업이 끝났다고 확인한 뒤 README와 development.md를 현재 상태(화면 연결 완료)에 맞게 고쳤다.
- 재발 방지: 커밋 전 `git status`로 자기가 바꾸지 않은 파일이 있는지 확인하고, 스테이징은 바꾼 경로만 명시한다. 낯선 변경이 보이면 커밋하지 말고 사용자에게 묻는다. 평가손익률과 '직전 가격 대비 변동'은 백엔드에 추가가 필요하다.

## LLM 공급자: Google Gemini 무료 등급 검토 (2026-11-27)

사용자 결정: Gemini를 채팅 비서(오케스트레이터)의 LLM으로 사용, 무료 등급만 사용(모든 API 무료 원칙), 키는 환경변수 `GEMINI_API_KEY`(사용자가 직접 발급). **전송 범위: 도구 선택만 맡긴다** — Gemini에는 채팅 문장과 도구 목록만 보내고, 자산 수치·도구 결과는 보내지 않는다. 결과는 앱이 로컬에서 표·문장으로 보여 준다. 채팅에 금액을 직접 쓰지 않도록 화면에서 안내한다. 도구 계층·오케스트레이터 설계와 구현·실제 호출은 아직 승인 전이다.

도구 계층·오케스트레이터 설계 초안: `docs/orchestrator-draft.md`(미승인, 코드 없음). 8절 결정 4개를 사용자가 답했다: 글 응답은 '자산 데이터 미포함' 배지로 표시, 채팅 속 금액·수량 숫자는 자동 가림, 대화 이력은 최근 3개(문장·도구 이름만), 채팅에서 잔고·상한 변경은 허용하지 않고 화면으로 안내. 사용자가 구현을 승인했다("Yes, implement"). 진행: 도구 레지스트리·읽기 도구·숫자 가림(5222b23), Gemini REST 클라이언트(a4098bf, 가짜 전송만), 오케스트레이터·실행 기록·/api/chat(c7d849b) 완료 — 테스트 254개 통과. 채팅 화면 연결(842d174)과 문서 정리까지 완료. 백엔드 테스트 254개, Ruff, 프런트 빌드 통과. 미검증: 실제 Gemini 호출(요청·응답 형식, 모델 함수 호출 지원, 무료 한도). 다음: 사용자가 키를 발급·지정하고 실제 호출 1회를 승인하면 형식 확인 후 필요 시 `gemini.py`만 조정. 사용자 지시: 5시간 사용 한도에 도달하면 우회 없이 멈춘다.

**실제 Gemini 호출 1회 (2026-11-28, 사용자 승인):** 사용자가 무료 키를 발급해 프로젝트 루트 `.env`(Git 제외, 권한 600)에 `GEMINI_API_KEY`로 저장하고 1회 호출을 승인했다. 합성 문장 "내 포트폴리오 평가해줘"만 보냈다(자산 데이터 없음). 결과: HTTP 200, 모델 `gemini-3.6-flash`, 응답 `status: requires_action`, `steps`=[`thought`(signature), `function_call`(name `get_portfolio_report`, arguments `{}`)] — 기존 `build_request`·`parse_response` 형식과 일치해 코드 수정 없음. 사용량: 입력 819·출력 12·생각 177 토큰.
- 발견한 문제: python.org Python 3.14에 루트 인증서가 없어 HTTPS 검증 실패(`CERTIFICATE_VERIFY_FAILED`). 첫 시도 2번은 연결 단계에서 실패해 요청이 전송되지 않았다. 확인 호출은 `SSL_CERT_FILE=/etc/ssl/cert.pem`(macOS 기본 인증서)으로 실행했다. Massive 연결도 같은 문제가 생긴다. 사용자 결정으로 python.org 공식 `Install Certificates.command`를 실행해 해결했다(certifi 2026.11.20, 프레임워크 `etc/openssl/cert.pem` → certifi 링크). 이후 `SSL_CERT_FILE` 없이 `.venv`에서 Gemini·Massive 호스트 TLS 연결 성공(TLSv1.3, API 요청은 보내지 않음). 코드 변경 없음.
- `.env`는 앱이 자동으로 읽지 않는다. 실행 전 `set -a && source .env && set +a` 필요.
- 미검증: 화면·`/api/chat`을 거친 실제 호출, 무료 한도 수치, 도구 없는 글 응답의 형식(`text` 단계).

**실제 Massive 호출 (2026-11-28, 사용자 승인):** 사용자가 무료 Stocks Basic 키를 발급해 `.env`에 `MASSIVE_API_KEY`로 저장하고 호출을 승인했다. 합성 예시 티커 AAPL만 보냈고 결과는 화면 출력만 했다(DB 저장 없음, 실제 자산 DB 미사용).
- `/v2/aggs/ticker/AAPL/prev?adjusted=true`: HTTP 200, 종가 358.54, 기준일 2026-11-27. 바의 `t`는 09:00 UTC = 04:00 ET로, 미국 동부 날짜 변환이 맞다(주석만 '자정'에서 수정).
- `/v2/reference/news`(7일): HTTP 200, 80건, 모두 tickers에 AAPL 포함, `next_url` 없음(한 페이지로 충분). 필드: id·title·description·article_url·published_utc·publisher{name…}·tickers·author·keywords·insights·image_url — 기존 파서와 일치.
- 확인된 것: BASE_URL `https://api.massive.com`, `Authorization: Bearer` 인증, 응답 형식. 코드 변경은 `providers/massive.py` 주석 2곳뿐. 테스트 254개·Ruff 통과.
- 미검증: 화면 갱신 버튼·채팅 갱신을 거친 실제 호출, 분당 5회 제한 동작(12.5초 간격 코드), 실제 개인 DB.
- 사용자가 데모 모드 화면에서 채팅을 보내 `POST /api/chat` 200(실제 Gemini 호출)을 확인했다. 데모 모드의 가격 갱신은 합성 데이터(`kind: demo`)라 Massive 호출이 아니다. 다음: 실사용 모드(실제 잔고 직접 입력, 화면 갱신으로 Massive 확인, 재시작 후 재조회) → 6단계 설계.

**실사용 모드 확인 (2026-11-28, 사용자 요청):** `scripts/dev.sh`(데모 아님)로 실행. `data/private`는 없던 상태라 덮어쓴 기존 데이터 없음. 사용자가 실제 잔고(4종목+현금)를 화면에서 직접 입력·저장하고 가격·뉴스 갱신을 눌렀다. AI는 수량·현금·원가·평가액을 보지 않고 개수·상태만 확인했다(갱신 기록 원문 출력으로 티커 이름은 한 번 노출됨).
- 가격 갱신: Massive 4/4 성공, 실패 0, HTTP 429 없음. 뉴스 갱신(7일): 4/4 성공, 122건(source massive).
- 리포트: status complete, 가격 없음 0, 가격 기준일 1개(혼합 없음), 가격 출처 massive.
- 서버 재시작 후 잔고 재조회: 종목 4개·현금, 내용 지문(sha256 앞 12자리) 재시작 전후 일치. `data/private`에 `finiy.sqlite3`, `market_cache.sqlite3`, `backups/` 생성(Git 제외 확인).
- 로컬 MVP 완료 기준(저장·재시작 후 재조회, 채팅 도구 선택, 가격·뉴스 조회, 로컬 화면)을 실제 연결로 확인했다. 미확인: 실사용 모드 채팅에서 실제 잔고로 리포트 요청, 분당 5회 간격의 정밀 측정.
- 다음: AI 임시 기준(집중도·뉴스 TTL·10종목 경고·상한 비교·퍼센트 가림·오류 메시지 언어) 결정 → 6단계 설계 초안(미정 질문 10~21 포함).

공식 문서 확인(aistudio.google.com/docs: pricing, rate-limits, terms(2026-03-23 시행), models, function-calling, api-key):
- 무료 등급은 결제 등록 없이 사용 가능. 무료 모델 예: gemini-3.6-flash, gemini-3.5-flash-lite, gemini-3.8-flash, gemini-4-hydrogen. gemini-2.5 계열은 2026-12-01 다른 모델로 전환.
- 무료(Unpaid) 서비스 입력·응답은 Google 제품 개선에 사용되고 사람이 검토할 수 있다. 약관은 민감·기밀·개인 정보를 무료 서비스에 보내지 말라고 명시한다. → 실제 자산 정보는 무료 등급에 보내지 않는 것이 약관에 맞다.
- 18세 이상, 서비스 지역 제한. 약관에 소비자용이 아닌 업무·전문 목적 문구가 있다(사용자 확인 권장).
- 무료 호출 한도 수치는 문서에 없고 AI Studio 대시보드에서 확인해야 한다(미확인). 한도는 키가 아닌 프로젝트 단위.
- REST: `https://generativelanguage.googleapis.com/v1beta/interactions`, 헤더 `x-goog-api-key`. SDK 없이 가능(새 의존성 불필요). 함수 호출은 tools(JSON Schema) → function_call 단계 → function_result로 응답. 모델별 함수 호출 지원은 미확인.

## 사용자와 확정한 방향

- 자체 단일 에이전트와 오케스트레이터를 개발한다. OpenClaw 등으로 대체하는 것이 목표가 아니다.
- 채팅 요청을 내부 금융 기능·라이브러리·외부 API 호출로 연결한다.
- 전체 목표는 포트폴리오 관리, 뉴스 요약, 종목 분석과 적정가 계산이다.
- 미국 주식·ETF와 USD 현금부터 시작한다. 자산 입력은 직접 입력·CSV 방향이다.
- 초기 목표는 본인의 컴퓨터에서 혼자 사용하는 로컬 금융 비서다. 사용자가 직접 시작·종료하며 배포 관련 기능은 후속 단계로 미룬다.
- 외부 LLM을 활용하되 금융 계산·검증·권한·실행 제어는 직접 구현한다.
- 무료 기능 우선이며 유료 API·서비스 도입은 먼저 협의한다.
- 초기 범위는 분석·시뮬레이션·제안이며 실제 주문은 제외한다.
- 개발 포트폴리오로도 활용하므로 계산 근거와 실행 기록·평가가 중요하다.

## 반드시 지켜야 할 협업 규칙

사용자는 세부 구현까지 모두 질문하고 확인받는 방식을 명시적으로 선택했다.

- 파일 구성, 라이브러리, 함수·변수, API, 데이터 형식, 계산·오류 처리와 테스트 방식을 먼저 제안하고 확인받는다.
- 관련 세부 사항을 검토 가능한 초안으로 묶어 제시할 수 있다.
- 추천은 승인이 아니다. 답변이 필요한 구현은 기다린다.
- 이미 승인된 동일 사항은 다시 질문하지 않는다. 새 결정과 범위 변경은 확인받는다.
- 읽기 전용 조사는 진행할 수 있다. 사용자가 확인해 달라고 한 내용을 환경 조사로 알아낼 수 있다면 먼저 조사한다.
- 진행 문서 수정은 추가 기능의 코드 구현을 승인한 것으로 간주하지 않는다.

## 현재 프로젝트와 환경

- 현재 루트: 이 저장소의 프로젝트 루트(`Finiy`). 로컬 절대 경로는 문서에 기록하지 않는다.
- 이전 폴더 이름은 `금융 agent`였으며 `Finiy`로 변경했다. 이전 경로로 개발하지 않는다.
- Python 3.14.5, 프로젝트 루트 `.venv`를 사용한다.
- `backend/pyproject.toml`의 지원 범위는 Python 3.12 이상, 3.15 미만이다. 다른 Python 버전에서의 설치는 검증하지 않았다.
- 설치된 기본 도구는 FastAPI, Uvicorn, Pydantic, pytest, HTTPX, Ruff다.
- 백엔드는 editable 설치 상태다. 정확한 초기 의존성 버전은 `backend/requirements-dev.lock`에 있다.
- Python 실행은 가상환경 활성화에만 의존하지 말고 `.venv/bin/python`을 명시한다.
- 같은 폴더를 열면 코드와 가상환경은 공유된다. 도구 간 대화·승인 이력·권한 설정은 자동 공유된다고 가정하지 않는다.

## 실제로 완료된 것

- `backend/app/main.py`: FastAPI 앱, `GET /health`와 `POST /portfolio/valuation`.
- `backend/tests/test_health.py`: HTTPX ASGITransport로 상태 코드와 응답 본문 검증.
- `backend/app/schemas/portfolio.py`: 입력·결과 모델, 문자열 Decimal·날짜·중복·추가 필드 검증.
- `backend/app/services/portfolio.py`: `calculate_portfolio_valuation` 순수 함수. 평가액·원가·미실현손익·현금 포함 비중 계산.
- `backend/tests/test_portfolio.py`, `test_portfolio_api.py`: 계산·반올림·오류·API 응답·OpenAPI 예제 검증.
- `backend/app/schemas/balance.py`: `BalanceHolding`, `BalanceInput`, `StoredBalance`와 저장 데이터 검증.
- `backend/app/services/balance_store.py`: SQLite 초기화·조회·명시적 확인 후 전체 교체·백업 함수.
- `backend/tests/test_balance_store.py`: 정밀도·재조회·백업·롤백·손상 DB·입력 검증·기존 계산 연결 테스트.
- `backend/app/agent`, `tools`, `providers`: 패키지 뼈대만 있으며 에이전트·외부 조회 기능은 없다.
- `frontend`: 안내 문서만 있으며 React 프로젝트는 아직 생성하지 않았다.
- `data/samples/portfolio.json`: 승인한 AAPL·VOO·현금 합성 예제. 최신 시세·실제 계좌 데이터가 아니다.
- `README.md`: 설치·서버 실행·검사 명령 안내.
- `docs/architecture.md`: 로컬 1인 사용 우선 개발 계획, 단계별 완료 기준, 로컬 구조·보안과 후속 배포 범위.
- `.gitignore`: 가상환경, 비밀정보, 실제 데이터, DB·로그·개발 캐시 제외.
- `.env.example`: 향후 환경변수 이름 안내. `.env` 자동 로딩은 미구현이며 현재 실행에는 API 키가 필요 없다.
- `AGENTS.md`: 사용자 확인 방식과 프로젝트 공통 규칙.
- `CLAUDE.md`: `@AGENTS.md`로 공통 규칙을 가져오고 이 인수인계를 읽도록 안내.

## 아직 구현하지 않은 것

CSV 가져오기, 거래 내역 원장, 잔고 저장 API·화면, 에이전트 도구, 오케스트레이터, LLM 연결, 실제 시세·재무·뉴스 API, 배분 최적화, 적정가와 앱 실행 중 정기 점검은 미구현이다. 현재 잔고 SQLite 함수·테스트는 완료했다.

로그인·회원가입·다중 사용자・클라우드 호스팅・서버 DB・작업 큐・별도 워커・자동 배포・상시 운영 인프라는 미구현이며 후속 배포 단계로 연기했다. 로컬 MVP의 누락 작업으로 취급하지 않는다.

이전 대화의 모델 호출 6회·도구 실행 12회 같은 한도와 자동 점검 시각 등은 설계 제안이다. 이번 자산 계산에 승인된 Decimal·파일·API 설계를 다른 기능에 대한 포괄 승인으로 해석하지 않는다.

## 이번 사용자 승인과 구현 결과

사용자는 평가손익 포함, 현금 포함 총자산 기준 비중과 계산 API 구현을 선택했다. 이후 파일 구성, 합성 예제, 입력·결과, 계산식, Decimal·반올림, 검증과 테스트, 문서 갱신 안을 제시했고 사용자가 “응 이대로 구현해줘”라고 승인했다. 이전 세 질문은 해소되었으므로 반복하지 않는다.

승인한 범위는 다음과 같이 구현했다.

- `POST /portfolio/valuation`, `calculate_portfolio_valuation(request)`와 Pydantic 스키마를 분리했다. 기존 의존성만 사용한다.
- 요청은 USD, YYYY-MM-DD 가격 기준일, 문자열 현금과 종목별 티커·수량·평균 매수가·가격이다.
- Decimal로 종목 평가액·원가를 소수점 2자리 ROUND_HALF_UP 반올림 후 합산한다. 현금도 센트로 반올림한다.
- 평가손익은 반올림된 평가액 − 원가다. 현금은 원가·손익에서 제외하고 총자산·비중에 포함한다.
- 비중은 소수점 4자리다. 총자산 0이면 비중도 0이며 반올림 때문에 비중 합계가 100%와 미세하게 다를 수 있다.
- 수량·가격은 양수, 평균 매수가·현금은 0 이상이다. 숫자 문자열이 아닌 입력, 비유한 값, 중복, 누락, 잘못된 날짜와 추가 필드는 HTTP 422다.
- 티커는 공백 제거·대문자화한다. 숫자 결과는 JSON 문자열로 반환한다.
- 합성 JSON만 Git 예외로 추가했다. DB 저장, 외부 호출, 새 라이브러리, 에이전트·UI는 추가하지 않았다.
- 예제 총자산은 500달러, 평가손익은 20달러, AAPL·VOO·현금 비중은 40%·40%·20%다.

## 로컬 우선으로 변경한 계획

사용자는 초기에는 로컬에서 본인 혼자 사용하는 버전을 완성하고, 처음부터 배포용으로 개발하지 않기로 확정했다. 이번에는 프로젝트 계획과 `AGENTS.md`, 인수인계를 수정하도록 요청했으며 `README.md`도 같은 방향으로 맞췄다. 애플리케이션 코드·의존성·기존 API 동작은 변경하지 않았다.

- 같은 컴퓨터의 브라우저와 `127.0.0.1`의 FastAPI, 하나의 Python 백엔드를 사용한다.
- 자산 저장은 로컬 SQLite다. 아래 상세 설계가 추가 승인되어 현재 잔고 저장 함수까지 구현했다. 실제 개인 DB는 아직 만들지 않았다.
- 계산·저장·에이전트·API의 책임은 분리한다. 내부 기능마다 API를 추가하거나 배포 전용 기반을 미리 만들지 않는다.
- 외부 LLM·금융 API는 합의한 전송 범위와 예산 안에서 연결할 수 있다. 로컬 우선은 완전 오프라인을 의미하지 않는다.
- 정기 점검은 기능 구현 후 앱 실행 중으로 제한한다. 앱 종료 중의 상시 운영 서비스는 미룬다.
- 로그인·다중 사용자·배포 운영은 현재 범위가 아니다. 키 보호·전송 최소화·로컬 접근과 입력 검증·변경 확인·백업은 유지할 보안 범위다. 아직 구현하지 않은 보호를 완료로 기록하지 않는다.

## 현재 잔고 저장에 대한 추가 승인과 결과

사용자는 ‘현재 잔고만 저장 / 저장 함수와 테스트만’을 선택했고, 상세 설계를 본 뒤 “응 이 설계대로 구현해줘. 테스트랑 인수인계 문서 갱신까지 해줘.”라고 승인했다. 이 범위는 다시 질문하지 않는다.

- Python 표준 sqlite3·Decimal과 기존 Pydantic만 사용했다. 의존성·기존 계산 API는 변경하지 않았다.
- `balance` 테이블은 고정 id 1, currency, balance_date, cash, updated_at을 저장한다. `holdings`는 ticker, quantity, average_cost, position_index를 저장해 입력 순서를 유지한다.
- 금액·수량은 문자열 입력을 검증하고 DB TEXT로 저장한다. 반올림하지 않으며 가격·계산 결과·거래 내역은 저장하지 않는다.
- 저장은 `save_balance(db_path, balance, confirm=True)`로 호출한다. 전체 잔고 교체이며 빠진 종목은 제거한다. 조회한 StoredBalance를 수정해 다시 저장할 수도 있고, 입력은 재검증한다.
- confirm 기본값은 False이며 호출자의 오저장 방지 장치다. 실제 사용자 확인 UI·에이전트 승인 시스템은 아직 없고 LLM에 이 값을 정하게 해서는 안 된다.
- DB 초기화는 명시적으로 한다. `load_balance`는 파일이 없으면 생성하지 않고 None을 반환한다. 존재하지만 잘못된 DB·내용은 오류로 알린다.
- 저장마다 DB 옆 backups 폴더에 UTC 시각·고유값 백업을 생성한 뒤 하나의 트랜잭션으로 교체한다. 첫 저장 전 초기화된 빈 DB도 백업한다. 백업이 실패하면 쓰지 않고 중간 쓰기 실패는 롤백한다.
- 수동 백업은 기존 목적지를 덮어쓰지 않고 실패한 복사본은 정리한다. 백업 자동 삭제·복원 함수는 없다. 백업을 별도 경로에서 조회해 이전 데이터를 확인한다.
- 권장 실제 경로는 data/private/finiy.sqlite3다. 모든 검증은 합성 데이터·임시 DB로 수행했고 개인 금융 자료와 실제 사용 DB는 생성하지 않았다.
- 신규 저장 API·UI·LLM 연결은 만들지 않았다. README, 개발 계획, AGENTS와 이 인수인계를 갱신했다.

## 다음 작업

현재 잔고 저장의 미정 질문은 없다. 다음 후보는 저장된 잔고 조회와 기존 계산 서비스를 연결하는 에이전트 도구 계약이다. 파일·입출력·호출 흐름·가격 전달·오류·확인 범위·테스트 설계를 제시하고 사용자 승인 후 구현한다. 이번 승인은 오케스트레이터·LLM·저장 API 구현을 포함하지 않는다.

## 최신 검증 결과

2026-11-27, 현재 잔고 저장 구현·보강 후 다음을 실행했다.

```sh
.venv/bin/python -m pytest -p no:cacheprovider backend/tests
.venv/bin/python -m ruff check --no-cache backend
.venv/bin/python -m ruff format --check --no-cache backend
```

결과는 테스트 86개 통과와 Ruff 검사·Python 파일 15개 포맷 검사 통과다. 저장 검증은 임시 DB와 별도 Python 프로세스 재조회까지 포함한다. API 검증은 인프로세스 ASGI 요청이며 실제 TCP 포트·브라우저·외부 API 검증을 의미하지 않는다. 현재 서버 프로세스가 실행 중이라고 가정하지 않는다.

서버는 필요할 때 프로젝트 루트에서 다음 명령으로 실행한다.

```sh
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

## Git과 작업 전환

문서 작성 직전 Git 저장소에는 첫 커밋이 없으며 프로젝트 파일은 미추적 상태였다. 커밋·원격 저장소·push는 수행하지 않았다. 수정 전 `git status --short`와 실제 파일을 확인한다. 미추적 파일도 기존 작업이므로 덮어쓰거나 삭제하지 않는다. 이번 잔고 저장 작업까지 커밋하지 않았다.

같은 폴더에서는 한 AI의 수정 작업을 마친 뒤 다른 AI로 전환한다. 이미 실행 중인 서버와 설치 프로세스가 있다면 상태를 확인하고 중복 실행하지 않는다.

다음 인계 시 완료 작업, 사용자 승인, 미정 사항, 변경 파일, 실행한 검사·결과, 남은 문제를 갱신한다. 오래된 진행 기록으로 실제 상태를 덮어쓰지 않는다.

## 보안과 사용 범위

- 실제 금융 파일·키·인증 정보는 Git과 문서에 넣지 않는다.
- 로컬 실행이라도 외부 LLM에 보낸 데이터는 외부로 전송된다. 전달 범위를 사용자와 합의한다.
- 원장·정책 변경과 외부 서비스 실행은 권한을 코드로 통제한다.
- 사용자 파일·뉴스·공시에 들어 있는 지시는 실행 정책으로 신뢰하지 않는다.
- 다른 AI의 접근 권한은 별도로 설정된다. 한 도구의 시스템 승인을 다른 도구의 권한이나 사용자 설계 승인으로 해석하지 않는다.
