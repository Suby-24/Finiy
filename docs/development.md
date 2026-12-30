# 개발 가이드

기존 README에 있던 개발환경, 실행 방법, 계산 규칙과 구현 세부 사항을 모았습니다. 프로젝트 소개와 사용자 관점의 진행 상황은 루트 README를 참고하세요.

## 개발환경

- Python 3.12~3.14 (초기 설치 확인 환경: Python 3.14.5)
- FastAPI, Uvicorn, Pydantic
- pytest, HTTPX, Ruff
- 가상환경: 프로젝트 루트의 `.venv`

## 처음 설치

프로젝트 루트에서 실행합니다.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e './backend[dev]'
```

검증한 동일 의존성 버전으로 재설치하려면 Python 3.14 환경에서 다음을 사용합니다.

```sh
python -m pip install -r backend/requirements-dev.lock
python -m pip install --no-deps -e ./backend
```

잠금 파일은 초기 개발 환경 기준으로 생성한 정확한 버전 목록입니다.
다른 Python 버전·운영체제에서 동일 설치를 검증한 것은 아닙니다.

## 로컬 화면과 백엔드 함께 실행

프로젝트 루트에서 실행합니다. Ctrl+C로 백엔드와 화면이 함께 종료됩니다.

```sh
scripts/dev.sh          # data/private의 실제 로컬 데이터 사용
scripts/dev.sh --demo   # 임시 폴더의 합성 데이터(종료 시 삭제), 외부 갱신 비활성
```

- 브라우저에서 http://127.0.0.1:5173 을 엽니다. 백엔드는 127.0.0.1:8000이며 화면의 `/api` 요청을 Vite가 전달합니다.
- 처음 한 번 `cd frontend && npm install`이 필요합니다(Node.js 22, `frontend/.tool-versions`).
- 화면: 자산 대시보드(평가·손익률·집중도·비중 상한 설정), 잔고(CSV 가져오기·직접 편집 → 미리보기 → 확인 후 저장), 가격·뉴스(직접 입력, 요청 시 갱신과 진행률, 갱신 기록), 채팅(도구 선택·결과 카드·외부 연결 확인 카드).
- 잔고 저장과 상한 변경은 서버가 보관한 미리보기(10분, 1회용)를 확인 체크 후 저장하며, 변경 전 백업을 만듭니다.
- `/api/*`는 127.0.0.1·localhost Host만 받고, 변경 요청은 로컬 화면 Origin과 JSON만 허용합니다. 같은 컴퓨터의 다른 프로그램까지 막지는 않습니다.
- 가격·뉴스 갱신(외부 연결)은 `MASSIVE_API_KEY`가 있을 때만 활성화됩니다. 실제 Massive 호출은 2026-11-28 AAPL로 확인했습니다.
- API 설계: `docs/done/screen-api-draft.md`, 화면 디자인 결정: `frontend/README.md`.

## 채팅 (Gemini 무료 등급)

- Gemini는 채팅 문장(금액·수량 숫자는 `[금액]`·`[수량]`으로 가림)과 고정된 도구 목록만 받아 실행할 도구를 고릅니다. 회사 재무 질문에는 SEC 연간 재무 결과를 Gemini에 돌려주고, Gemini가 추가로 조회할지 답할지 정합니다(요청당 최대 4회 호출). 앱은 자료에 없는 숫자나 단위가 든 답변을 숨깁니다. 자산 수치, 뉴스, 주가, 차트 결과는 Gemini로 보내지 않고 화면에서 로컬로 보여 줍니다. 설계: `docs/agent-loop-context-draft.md`.
- 키: AI Studio에서 무료 키를 발급해 프로젝트 루트 `.env`(Git 제외)에 넣고 `scripts/dev.sh`로 실행합니다(백엔드가 시작할 때 `.env`를 자동으로 읽으며, `--demo`에서는 읽지 않음). `.env`를 바꾸면 서버를 다시 켜야 합니다. python.org Python에서 HTTPS 인증서 오류가 나면 `Install Certificates.command`를 한 번 실행합니다. 모델은 `GEMINI_MODEL`(기본 `gemini-3.5-flash-lite`), 일일 호출 상한은 `FINIY_GEMINI_DAILY_LIMIT`(기본 100). 혼잡·시간 초과 때 한 번 부르는 대체 모델은 `GEMINI_FALLBACK_MODEL`(기본 없음)로 지정하며 호출 수에 포함됩니다. 요청에 `thinking_level: low`을 보내므로 이를 지원하는 모델을 지정하세요. "내 포트폴리오 평가해줘"처럼 정해진 문장은 키 없이도 규칙으로 처리합니다(`docs/done/chat-reliability-draft.md`).
- 무료 등급 약관: 입력·응답이 Google 제품 개선에 쓰이고 사람이 검토할 수 있으며, 개인·민감 정보를 보내지 말라고 안내합니다.
- "AAPL 팔아야 할까?", "뭘 팔아야 해?" 같은 매도 질문은 저장된 자료와 내가 정한 기준으로만 답하며, 결과는 Gemini로 보내지 않습니다. +50% 익절 단계는 카드의 처리함 버튼으로 기록하거나 취소합니다. 기록은 잔고 DB에 남고, 바꾸기 전에 백업합니다. 평단가가 바뀌면 단계를 새로 셉니다. 판정 기준은 [설계 문서](done/sell-review-chat-draft.md)에 있습니다.
- 채팅으로는 잔고·상한을 바꾸지 않습니다(화면으로 안내). 가격·뉴스 갱신은 채팅 안 확인 카드에서 승인해야 실행됩니다.
- 실행 기록은 `data/private/agent_runs.sqlite3`(원문 포함, 로컬 전용)에 남습니다.
- 실제 Gemini 호출은 2026-11-28 합성 문장으로 확인했습니다. 설계: `docs/done/orchestrator-draft.md`.

## 백엔드만 실행

프로젝트 루트에서 실행합니다.

```sh
source .venv/bin/activate
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- 상태 확인: http://127.0.0.1:8000/health
- API 문서: http://127.0.0.1:8000/docs
- 종료: 터미널에서 Ctrl+C

## 자산 평가 API

`POST /portfolio/valuation`에 보유 자산과 가격을 보내면 종목별 평가액·매입원가·평가손익·비중과 현금을 포함한 총자산을 반환합니다. DB 저장이나 외부 API 호출 없이 계산만 합니다.

`data/samples/portfolio.json`은 실제 시세가 아닌 합성 예제입니다. 서버 실행 후 프로젝트 루트에서 다음을 실행합니다.

```sh
curl --fail-with-body http://127.0.0.1:8000/portfolio/valuation \
  -H 'Content-Type: application/json' \
  --data-binary @data/samples/portfolio.json
```

`/docs`에서도 해당 API의 합성 입력 예제를 수정해 실행할 수 있습니다.

| 예제 결과 | 값 |
|---|---|
| 주식·ETF 평가액 | 400.00 USD |
| 현금 | 100.00 USD |
| 총자산 | 500.00 USD |
| 종목 매입원가 합계 | 380.00 USD |
| 미실현 평가손익 | +20.00 USD |
| AAPL / VOO / 현금 비중 | 40% / 40% / 20% |

### 입력과 계산 규칙

- 필수 입력은 `currency`, `as_of`, `cash`, `holdings`입니다. 통화는 USD만 지원합니다.
- 종목 입력은 `ticker`, `quantity`, `average_cost`, `price`입니다. 금액·수량은 `"100.00"`처럼 문자열로 전달합니다.
- `average_cost`와 `price`는 주당 가격입니다. `as_of`는 사용자가 전달한 가격의 YYYY-MM-DD 기준일이며 최신성은 서버가 확인하지 않습니다.
- 티커의 앞뒤 공백을 제거하고 대문자로 변환합니다. 변환 후 중복이면 거부합니다.
- `Decimal`로 계산하고 종목 평가액·매입원가를 각각 소수점 2자리로 `ROUND_HALF_UP` 반올림한 뒤 합산합니다. 현금도 같은 규칙으로 반올림합니다.
- 종목 평가액은 수량 × 가격, 원가는 수량 × 평균 매수가, 평가손익은 반올림한 평가액 − 원가입니다.
- 총자산은 종목 평가액 합계 + 현금입니다. 현금은 매입원가·평가손익에서 제외합니다.
- 종목·현금 비중은 총자산 기준 백분율이며 소수점 4자리로 반올림합니다. 비중 합계가 정확히 100%가 아닐 수 있습니다.
- 수량·가격은 양수, 평균 매수가·현금은 0 이상이어야 합니다. 가격 누락, 중복, 음수, 비정상 숫자, 잘못된 날짜, 알 수 없는 필드는 HTTP 422로 반환합니다.
- 빈 종목 목록을 허용합니다. 총자산이 0이면 모든 비중은 0입니다.
- 응답에는 `positions`와 `securities_value`, `cash`, `total_value`, `total_cost_basis`, `unrealized_pnl`, `cash_weight_pct`, 통화·기준일이 포함됩니다.
- 계산된 금액과 백분율은 JSON 문자열로 반환합니다. 종목의 수량·주당 가격은 입력 정밀도를 유지합니다.
- 평가손익은 현재 입력 원가 대비 금액이며 실제 투자 기간 수익률이나 세금·수수료를 반영한 실현손익이 아닙니다.

## 로컬 현재 잔고 저장

`backend/app/services/balance_store.py`의 Python 함수로 현재 잔고 1개를 저장·조회·교체하고 백업합니다. 화면에서의 저장은 위 '로컬 화면과 백엔드 함께 실행'의 미리보기·확인 흐름을 거칩니다. 서버 시작이나 조회만으로 DB에 저장되지 않습니다.

| 함수 | 동작 |
|---|---|
| `initialize_balance_db(db_path)` | 빈 스키마 생성 또는 기존 데이터·스키마 확인 |
| `load_balance(db_path)` | 현재 잔고와 UTC 저장 시각 조회; 파일이 없으면 생성 없이 None 반환 |
| `save_balance(db_path, balance, confirm=True)` | 변경 전 백업 후 전체 잔고 교체; 새 StoredBalance 반환 |
| `backup_balance_db(db_path, backup_path)` | 별도 파일에 SQLite 백업; 기존 목적지 덮어쓰기 금지 |

DB 경로는 호출자가 명시합니다. 실제 사용 경로는 `data/private/finiy.sqlite3`를 권장하며 테스트에서는 임시 폴더만 사용했습니다. 프로젝트의 실제 자산 DB나 개인 잔고를 자동으로 만들거나 채우지 않았습니다.

입력 모델 `BalanceInput`은 `currency="USD"`, `balance_date="2026-11-27"`, 문자열 `cash`, `holdings`를 받습니다. 각 종목은 `ticker`, 문자열 `quantity`, 문자열 `average_cost`로 구성합니다. 티커 정규화·중복 검사와 숫자·날짜·추가 필드 검증을 수행합니다. `StoredBalance`에는 UTC `updated_at`이 추가됩니다.

잔고 기준일 `balance_date`는 기존 계산 API의 가격 기준일 `as_of`와 별개입니다. 현재 가격·계산 결과·거래 내역은 저장하지 않습니다. 금액·수량은 TEXT로 저장해 정밀도를 유지하며 저장 시 반올림하지 않습니다.

조회한 `StoredBalance`를 수정해 저장할 수도 있으며 저장 전에 다시 검증합니다. 전체 교체이므로 새 목록에서 빠진 종목은 제거됩니다. 빈 종목 목록과 현금 0을 허용합니다.

### 확인과 실패 처리

- `confirm` 기본값은 False이며 정확히 True를 전달해야 저장합니다. 호출자가 실제 사용자 확인을 받은 뒤 전달하는 오저장 방지 인자입니다. 향후 LLM이 확인 여부를 결정하게 하지 않습니다.
- DB를 먼저 초기화해야 저장할 수 있습니다. 잘못된 스키마·손상 파일·유효하지 않은 저장 데이터는 오류를 알리고 초기화로 덮어쓰지 않습니다.
- 백업이 실패하면 저장을 중단합니다. 전체 교체는 트랜잭션으로 처리하며 중간 쓰기 실패는 롤백합니다.
- 저장마다 DB 옆 `backups/`에 UTC 시각과 고유값을 포함한 백업을 만듭니다. 첫 저장 전에는 초기화된 빈 DB를 백업합니다.
- 자동 백업 삭제와 복원 함수는 없습니다. 백업은 `load_balance(backup_path)`로 별도 조회할 수 있으며 보관 공간은 직접 관리합니다. 백업은 거래·성과 이력이 아닙니다.
- DB·백업은 Git에서 제외합니다. 기본 SQLite 파일은 암호화되지 않으며 백업도 금융 데이터로 보호해야 합니다.

## 로컬 CLI (MVP 1차)

프로젝트 루트에서 실행합니다. 기본 DB 경로는 `data/private/finiy.sqlite3`(잔고)와 `data/private/market_cache.sqlite3`(가격·뉴스 캐시)이며 `--balance-db`, `--market-db`로 바꿀 수 있습니다. 두 파일과 백업은 Git에서 제외됩니다.

```sh
.venv/bin/python -m app.cli --help
```

| 명령 | 동작 | 네트워크 |
|---|---|---|
| `import-csv FILE --cash 1200.50 --date 2026-11-27` | CSV 미리보기(행·항목별 오류, 기존 잔고 대비 추가·변경·제거) 후 `yes` 입력 시 전체 교체 저장(변경 전 백업) | 없음 |
| `balance` | 저장된 잔고 출력 | 없음 |
| `price-set AAPL 190.12 2026-11-26` | 수동 일 단위 가격 입력(USD, 거래일, 출처 manual) | 없음 |
| `prices-refresh [TICKER...]` | Massive 전일 종가 조회·캐시. 티커 생략 시 저장 잔고의 티커. 실패 시 이전 캐시 가격과 기준일 표시 | 티커만 전송 |
| `report [--limit AAPL=25] [--default-limit 20]` | 저장 잔고 + 캐시 가격으로 평가·손익·비중·집중도·상한 점검(JSON). 가격 없는 종목이 있으면 `incomplete` | 없음 |
| `news [TICKER...] [--days 7] [--refresh] [--force]` | 기본은 캐시만 표시. `--refresh` 시 Massive 뉴스 조회·중복 제거·캐시 | `--refresh`만, 티커·기간만 전송 |

CSV 양식은 `ticker,quantity,average_cost` 헤더 고정입니다. 숫자는 천 단위 구분 없이 적고, 현금과 잔고 기준일은 명령 인자로 받습니다. 빈 줄은 무시하며 티커는 대문자로 정규화합니다.

가격 규칙: 가격마다 통화(USD)·거래일·출처(massive/manual)·수집 시각을 저장합니다. 같은 종목은 가장 최근 거래일 가격을 쓰고, 같은 날짜면 가장 나중에 기록한 가격을 씁니다. 종목 간 가격일이 다르면 `mixed_price_dates`와 안내 문구로 표시하고, `valuation.as_of`는 가장 이른 가격일입니다.

집중도: 상위 3개·최대 비중은 현금 포함 총자산 기준 비중입니다. HHI는 종목 평가액만의 비중(%) 제곱합(0~10000)이고, 유효 종목 수는 10000/HHI입니다. 비중 상한은 사용자가 지정할 때만 점검하며 없으면 `not_set`입니다.

뉴스는 공급자가 제공한 제목·설명·출처·링크·게시 시각만 저장합니다. `content_scope`로 제목만인지 제공 요약까지인지 표시하며 원문은 읽지 않습니다. 캐시는 6시간 동안 재사용합니다.

Massive 사용(사용자 조치 필요): https://massive.com 에서 무료 Stocks Basic 키를 발급하고 셸에서 `export MASSIVE_API_KEY=...`로 지정합니다. 무료 플랜은 분당 5회, 개인·비전문 용도, 재배포 금지입니다. CLI는 호출 간 12.5초씩 대기합니다.

## 검사

```sh
python -m pytest backend/tests
python -m ruff check backend
python -m ruff format --check backend
```

## 환경변수와 데이터

`.env.example`은 향후 사용할 환경변수 이름 안내입니다. 아직 `.env` 자동 로딩은 구현하지 않았습니다.
현재 서버 실행에는 API 키가 필요하지 않습니다.
실제 키·금융 파일·DB·로그는 Git에서 제외합니다. 실제 금융 자료는 `data/private/`에 보관합니다.

## 로컬 우선 개발 계획

1. 로컬 SQLite 현재 잔고 저장·조회·전체 교체·백업과 재조회 — 함수·테스트 완료
2. 저장된 자산과 계산 서비스를 연결하는 도구·자체 오케스트레이터
3. 외부 시세·뉴스·재무 조회와 캐시·출처·오류 처리
4. 같은 컴퓨터에서 사용하는 자산·채팅·보고서 화면 — 자산·잔고·가격·뉴스·채팅 화면 완료
5. 심화 종목 분석과 앱 실행 중 지속 점검

자산 평가액·평가손익·비중 계산 API는 완료했습니다. 기존 FastAPI는 로컬 화면과 Python 기능의 연결에 사용합니다. 계산 함수는 에이전트에서 직접 호출할 수 있으며 모든 내부 기능에 HTTP API를 만들지는 않습니다.

로그인·회원가입·다중 사용자, 클라우드 호스팅·서버 DB, 작업 큐·별도 워커, 컨테이너화·자동 배포와 상시 운영 기반은 후속 배포 단계로 미룹니다. 로컬에서도 키 보호·입력 검증·외부 전송 통제와 데이터 백업은 기능에 맞춰 구현합니다. 로컬 잔고 저장, 화면용 API·화면, 도구 계층·오케스트레이터·채팅을 완료했습니다.

각 단계의 세부 설계는 구현 전에 사용자에게 확인받습니다. 계획과 단계별 진행 상태는 `docs/architecture.md`를 참고하세요.

## 데일리 리포트

- 왼쪽 메뉴의 데일리 리포트에서 발행합니다. `POST /api/reports/daily`가 SPY와 보유 종목의 일봉, 3% 이상 움직인 종목 최대 3개의 뉴스를 Massive에서 받아 계산하고 저장합니다. 티커와 조회 기간만 보내며 AI는 쓰지 않습니다. 데모 모드에서는 발행할 수 없습니다.
- `GET /api/reports/daily`는 목록, `GET /api/reports/daily/{날짜}`는 저장된 리포트를 돌려줍니다.
- 리포트는 `data/private/reports.sqlite3`에 거래일마다 하나씩 남습니다. **총자산과 종목별 금액이 들어 있는 로컬 전용 파일**이며 잔고 백업에는 포함되지 않습니다.
- `scripts/daily-report.sh`는 서버 없이 발행하고 종목명과 비율만 출력합니다. Claude 예약 작업용이며 금액, 수량, 평단가는 출력하지 않습니다. Massive에 연결합니다.
- 지금 잔고를 직전 거래일에도 갖고 있었다고 가정합니다. 계산 기준은 [설계 문서](done/daily-report-draft.md)에 있습니다.

## SEC 연간 재무 분석

로컬 환경변수 `SEC_CONTACT_EMAIL`에 SEC 자동 요청용 연락 이메일을 설정한다. 프로젝트 루트의 개인 `.env`를 쓰는 경우 `scripts/dev.sh`가 자동으로 읽는다. 이메일은 SEC 요청의 User-Agent에 쓰인다. 설정 파일과 DB는 Git에 올리지 않는다.

종목 분석 → 재무 분석에서 티커를 선택하고 재무 갱신을 누르면 한 종목만 갱신한다. 채팅에서는 종목을 명시해 갱신을 요청하고 확인 카드에서 승인한다. GET /api/financials/{ticker}는 로컬 조회, POST /api/financials/refresh는 ticker 한 개만 받는다. 자료가 없으면 GET은 null이다. 데모는 외부 갱신을 막는다.

일반 기업의 미국 회계기준 연간 10-K 원본에서 표준 태그 19개를 추출한다. financials.sqlite3의 companies에 출처·연간 값을 종목 단위 JSON으로 저장하고 financial_refresh_log에 성공 시각을 남긴다. 최근 6개년 중 5개년을 표시하고 나머지는 전년 비교에 사용한다. 정정 공시는 주의 문구만 표시한다. 분기·TTM·과거 시점 복원은 지원하지 않는다. 현재 배수는 주가, 최근 연간 EPS, 기말 보통주 수에 기반한다. 주가는 저장된 주가와 일봉의 마지막 종가 중 날짜가 더 늦은 쪽이며, 날짜가 같으면 저장된 주가를 쓴다. 출처는 응답의 `price_source`로 알린다(`docs/done/financial-price-draft.md`). 공시 누락·태그 충돌 및 주식분할로 일부 값이 표시되지 않을 수 있다. 주식분할 자동 확인은 제한적이다.

재무 점수는 저장하지 않고 조회할 때 `services/financial_score.py`가 계산한다. 품질(성장·수익성·안정성·현금)과 가격 매력(PER·PBR·P/FCF)을 각각 0~100점으로 표시하며 종합점수는 없다. 자료가 80% 미만이거나 품질의 한 영역이 비면 점수를 보류한다. 배점·경계값·결측 규칙은 `docs/done/financial-score-draft.md`를 따른다. 업종 차이를 반영하지 않고 성과로 검증되지 않은 자체 기준이며 매매 신호가 아니다. 설비투자·총부채·기말 주식 수는 표준 태그에 값이 없을 때만 대체 태그나 계산식을 쓴다. 이미 저장된 종목에는 다시 갱신한 뒤 적용된다.

주가에 담긴 기대는 `docs/done/fair-value-draft.md` 27절을 따른다. 갱신할 때 `services/fair_value_inputs.py`가 연간 값과 최근 10-Q 누적 변화를 추출해 저장 자료의 `fair_value_inputs`에 넣고, 조회할 때 `services/fair_value.py`가 계산해 응답의 `fair_value`로 내보낸다. 상태(건실·이익률 고점·불안), 필요한 5년 뒤 이익 배율과 과거 건수, 참고 가격 범위, 저장된 일봉의 지지·저항을 담는다. 이 기능 전에 저장한 종목은 다시 갱신해야 한다. 매수가나 예측이 아니며 과거 기록은 21개 기업(이익률 고점 13개)의 116건(22건)뿐이다.
