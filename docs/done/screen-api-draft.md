# 화면용 API 설계 (구현됨)

작성·구현: 2026-11-27, Claude Code. 사용자가 7절의 결정에 답하고 "Yes, implement"로 구현을 승인했다. 8절 순서대로 구현·테스트했다. 실제 Massive 호출은 포함하지 않았다.

목표: `frontend/`의 디자인 시안(합성 데이터)을 로컬 백엔드의 실제 기능에 연결한다. 기존 서비스 함수를 재사용하고, 화면에 필요한 만큼만 HTTP API를 추가한다. 에이전트·LLM·오케스트레이터는 범위 밖이다.

## 1. 실행 구조

```
브라우저 ── http://127.0.0.1:5173 (Vite 개발 서버)
              └─ /api/* 프록시 ──> http://127.0.0.1:8000 (FastAPI, uvicorn)
                                       ├─ services/*  (기존 계산·저장·캐시)
                                       ├─ data/private/finiy.sqlite3        (잔고)
                                       └─ data/private/market_cache.sqlite3 (가격·뉴스·갱신 기록)
```

- 브라우저 입장에서는 같은 출처(5173)라 CORS 허용 헤더를 추가하지 않는다. 다른 사이트에서 오는 교차 출처 읽기는 기본으로 막힌다.
- 기존 `GET /health`, `POST /portfolio/valuation`은 그대로 둔다.
- 데이터 경로는 `FINIY_DATA_DIR` 환경변수(기본 `data/private`)로 정한다. 테스트는 임시 폴더를 쓴다.

## 2. 로컬 접근 통제

| 통제 | 내용 | 막는 위험 |
|---|---|---|
| 루프백 바인딩 | uvicorn `--host 127.0.0.1` | 같은 네트워크의 다른 기기 접속 |
| Host 헤더 검사 | `127.0.0.1:8000`, `localhost:8000`, `127.0.0.1:5173`, `localhost:5173`만 허용 (Starlette `TrustedHostMiddleware`) | DNS 리바인딩 |
| Origin 검사 | 상태를 바꾸는 요청(POST·PUT·DELETE)은 `Origin`이 위 로컬 출처일 때만 허용. 없거나 다르면 403 | 다른 웹사이트가 보내는 위조 요청(CSRF) |
| JSON 본문 강제 | 변경 요청은 `Content-Type: application/json`만 허용 | 단순 폼 전송을 통한 우회 |
| 실행별 토큰 | 사용하지 않음(사용자 결정). 같은 컴퓨터의 다른 프로그램은 막지 못한다 | — |

로그인은 범위 밖이다. 이 통제는 로컬 1인 사용 전제이며 "보안 보장"이 아니다.

## 3. 엔드포인트

모든 금액·수량은 기존과 같이 **문자열 Decimal**로 주고받는다. 오류 형식은 `{ "error": { "code", "message", "issues"?: [{row, field, message}] } }`로 통일한다.

| 메서드·경로 | 용도 | 외부 연결 | 재사용 함수 |
|---|---|---|---|
| `GET /api/status` | DB 존재 여부, Massive 키 설정 여부(값은 노출 안 함), 버전 | 없음 | — |
| `GET /api/balance` | 현재 저장 잔고 (없으면 `null`) | 없음 | `load_balance` |
| `POST /api/balance/preview/csv` | `{csv_text, cash, balance_date}` → 미리보기 | 없음 | `preview_csv_import` |
| `POST /api/balance/preview/manual` | `{cash, balance_date, holdings[]}` → 같은 미리보기 형식 | 없음 | 신규 `preview_balance_input` |
| `POST /api/balance/commit` | `{preview_id, confirm: true}` → 저장 결과 | 없음 | `apply_csv_import` |
| `GET /api/report` | 평가·집중도·상한 진단 + **평가손익률** | 없음 | `build_portfolio_report` + 추가 계산 |
| `GET /api/prices` | 보유 종목별 최신 가격, **직전 가격·변동**, 가격 없음 상태 | 없음 | `latest_price` + 신규 `previous_price` |
| `POST /api/prices/manual` | `{ticker, price, price_date}` | 없음 | `set_manual_price` |
| `POST /api/prices/refresh` | `{tickers?}` → `job_id` (작업 시작) | **있음 (티커만)** | `refresh_prices` |
| `GET /api/news?days=7&ticker=` | 캐시된 뉴스 | 없음 | `collect_news(provider=None)` |
| `POST /api/news/refresh` | `{days, force}` → `job_id` | **있음 (티커·기간만)** | `collect_news` |
| `GET /api/refresh-log?limit=20` | 최근 갱신 기록 | 없음 | 신규 |
| `GET /api/jobs/{job_id}` | 갱신 작업 진행률·결과 | 없음 | 신규 |
| `GET /api/limits` | 저장된 비중 상한 | 없음 | 신규 |
| `POST /api/limits/preview` | `{default_pct?, per_ticker{}}` → 변경 전·후 비교, `preview_id` | 없음 | 신규 |
| `POST /api/limits/commit` | `{preview_id, confirm: true}` | 없음 | 신규 |

### 잔고 저장 흐름 (확인 강제)

1. 화면이 preview 요청 → 서버가 검증·비교한 미리보기와 `preview_id`(무작위, 10분 만료)를 돌려준다. 미리보기 내용은 **서버 메모리**에 보관한다.
2. 사용자가 화면에서 체크하고 "잔고 교체 저장"을 누름 → `commit`에는 `preview_id`와 `confirm: true`만 보낸다. 클라이언트가 미리보기와 다른 데이터를 끼워 넣을 수 없다.
3. 서버는 기존 규칙대로 변경 전 백업 + 트랜잭션 + "미리보기 이후 잔고 변경 시 거부(409)"를 적용한다. 한 번 쓴 `preview_id`는 폐기한다.
4. 서버를 재시작하면 미리보기는 사라진다(다시 미리보기).

## 4. 백엔드에 새로 필요한 것

| 항목 | 내용 |
|---|---|
| `app/api/` | `security.py`(Host·Origin·JSON 검사), `balance.py`, `market.py`, `report.py` 라우터, `errors.py` |
| `app/config.py` | 데이터 경로, 허용 출처 목록 |
| 평가손익률 | 승인된 규칙: 손익 ÷ 매입원가 × 100, 소수 2자리 ROUND_HALF_UP, 원가 0이면 `null`, 현금 제외. 기존 `ValuationResponse`는 바꾸지 않고 리포트 쪽에 `pnl_rate_pct` 필드로 추가 |
| 직전 가격 | 최신 가격보다 이전 거래일의 가장 최근 가격. 변동 = 최신 − 직전, 변동률 소수 2자리. 두 날짜를 함께 반환 |
| 갱신 기록 | `market_cache.sqlite3`에 `refresh_log` 테이블(시각, 종류, 요청 종목, 성공·실패 종목, 오류 요약). 키·수량은 기록하지 않음 |
| 직접 편집 미리보기 | CSV 미리보기와 같은 비교 로직을 `BalanceInput`에도 쓰도록 분리 |
| 비중 상한 | 잔고 DB에 `weight_limits` 테이블(기본 상한 1행 + 종목별 상한). 변경은 잔고와 같은 미리보기 → 확인 → 백업 후 저장. 상한은 0 초과 100 이하 퍼센트 문자열. 기존 DB에는 테이블이 없으면 추가만 하고 기존 데이터는 건드리지 않음 |
| 갱신 작업 | 버튼을 누를 때만 서버 프로세스 안의 스레드 1개로 실행. 동시에 1개만(실행 중이면 409). 종목마다 진행률을 갱신하고 화면은 1초 간격으로 `GET /api/jobs/{id}`를 확인. 앱 종료 시 중단되며 예약·상시 실행은 없음. 작업 기록은 메모리에만 두고 결과는 `refresh_log`에 남김 |

새 Python 의존성은 없다(CSV는 파일 업로드 대신 브라우저가 읽은 텍스트를 JSON으로 보내 `python-multipart`를 피함).

## 5. 프런트엔드 변경

- `src/api/client.ts`: fetch 래퍼(JSON, 오류 형식 처리). 모든 요청은 상대 경로 `/api/...`.
- `vite.config.ts`: `/api` → `http://127.0.0.1:8000` 프록시.
- 페이지별 합성 데이터를 API 응답으로 교체. 로딩·오류·데이터 없음(잔고 없음, 가격 없음) 상태 화면 추가.
- 금액 표시 형식은 유지하되 계산은 하지 않는다(백엔드 값만 표시).
- `src/mock/data.ts`는 삭제한다. 합성 데이터는 백엔드 데모 모드가 제공한다(아래).

## 5-1. 실행 방법과 데모 모드

- 프로젝트 루트의 `scripts/dev.sh` 한 개로 uvicorn(127.0.0.1:8000)과 Vite(127.0.0.1:5173)를 함께 띄우고, Ctrl+C로 둘 다 종료한다.
- `scripts/dev.sh --demo`는 데모 모드: 실행할 때마다 **임시 폴더**에 합성 잔고·수동 가격·예시 뉴스를 채운 DB를 만들고 그 경로를 쓴다. `data/private/`는 읽거나 쓰지 않는다. 화면 상단에 "데모 모드 · 합성 데이터" 배너를 표시하고, 데모 모드에서는 외부 갱신 버튼을 막는다.
- 일반 모드는 `data/private/`의 실제 로컬 DB만 사용한다. DB가 없으면 화면에서 "잔고 없음 → CSV 가져오기"로 안내하며, 빈 DB 생성은 첫 저장 확인 때 한다.

## 6. 테스트·검증

- 백엔드: HTTPX ASGI로 각 엔드포인트의 정상·검증 오류·Host/Origin 거부·preview 만료·재사용 거부·409 충돌·외부 공급자 가짜 응답을 테스트. 실제 Massive 호출은 하지 않는다.
- 프런트: `tsc` + 빌드, 브라우저에서 임시 DB + 합성 데이터로 흐름 확인(가져오기 → 미리보기 → 저장 → 대시보드 반영).
- 실제 개인 DB는 만들지 않는다.

## 7. 사용자 결정 (2026-11-27)

1. 비중 상한: 로컬 DB에 저장하고, 바꿀 때마다 확인 후 저장
2. 가격·뉴스 갱신: 요청할 때 작업을 시작하고 진행률을 표시
3. 접근 통제: Host·Origin 검사만 사용하고 실행별 토큰은 쓰지 않음
4. 실행: 명령 하나로 실행하고 데모 모드(합성 데이터) 유지

## 8. 구현 순서 (승인 시)

1. 설정·접근 통제·오류 형식 + `/api/status`, `/api/balance` (테스트)
2. 잔고 미리보기·저장 API (CSV·직접 편집, preview_id)
3. 리포트(손익률)·가격(직전 가격·수동 입력)·뉴스 조회·갱신 기록
4. 비중 상한 저장 흐름
5. 갱신 작업(진행률) — 가짜 공급자로만 테스트
6. 데모 모드와 `scripts/dev.sh`
7. 프런트 연결(페이지별), 로딩·오류·빈 상태
8. 통합 확인, 문서·인수인계

실제 Massive 호출은 이번 구현에 포함하지 않는다(별도 승인).

## 9. 구현 결과 메모

- `/api/*`에만 Host·Origin·JSON 검사를 적용했다. 기존 `/health`, `/portfolio/valuation`의 동작과 오류 형식은 그대로다.
- 확인 값 `confirm`은 JSON `true`만 허용한다(`1`, `"true"` 거부). Pydantic `Literal[True]`가 `1`을 통과시키는 문제를 테스트로 발견해 `StrictBool`로 바꿨다.
- 데모 데이터의 가격·뉴스 출처는 `demo`로 표시해 실제 데이터와 구분한다.
- 미리보기 도구(Claude 데스크톱)의 실행 환경에서는 `scripts/dev.sh`를 직접 실행할 수 없어, 셸에서 스크립트를 띄우고 미리보기는 URL에 연결했다.
