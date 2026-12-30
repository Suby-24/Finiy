# 도구 계층·오케스트레이터 설계 (구현됨 — 실제 Gemini 호출 1회 확인)

작성·구현: 2026-11-27, Claude Code. 사용자가 8절 결정에 답하고 "Yes, implement"로 승인했다. 9절 1~7단계를 구현했고, 8단계(실제 Gemini 호출)는 2026-11-28 사용자 승인으로 1회 확인했다(10절).

## 1. 이미 정한 원칙 (사용자 결정)

- LLM: Google Gemini **무료 등급만**. 키는 환경변수 `GEMINI_API_KEY`(사용자가 직접 발급).
- Gemini에는 **채팅 문장과 도구 목록만** 보낸다. Gemini는 실행할 도구와 인자만 고른다.
- 자산 수치·도구 실행 결과는 Gemini에 보내지 않는다. 결과는 앱이 로컬에서 표·문장으로 보여 준다.
- 금융 계산·검증·권한·저장은 기존 코드가 맡는다. LLM에게 확인(confirm) 판단을 맡기지 않는다.
- 외부 연결(Massive 갱신, Gemini 호출)의 실제 실행은 별도 승인 후.

## 2. 흐름 (요청 1건)

```
사용자 채팅
  → ① 로컬 사전 점검: 길이(최대 500자), 금액·수량·퍼센트 자동 가림(8절 2)
  → ② Gemini 1회 호출: system 지시 + 도구 선언 + 가린 채팅 문장 + 최근 3개 대화(사용자 문장·고른 도구 이름만)
  → ③ 응답 검증: 등록된 도구인지, 인자 스키마, 호출 수 ≤ 3, 금지 도구 아님
  → ④ 권한별 실행
       읽기(로컬)   → 즉시 실행
       외부 연결    → 화면에 확인 카드 → 사용자가 승인하면 기존 갱신 작업 시작
       변경(저장)   → 채팅에서는 제공하지 않음, 잔고·대시보드 화면으로 안내
  → ⑤ 결과를 로컬 템플릿으로 표시 (카드·표·한국어 문장). Gemini 2차 호출 없음
  → ⑥ 실행 기록 저장
```

Gemini가 도구 없이 글만 돌려주면 그대로 보여 주되 **"자산 데이터 미포함 · 일반 답변"** 배지를 붙인다. system 지시로 개별 종목 매수·매도 권유를 하지 않고 짧게 답하도록 제한한다.

## 3. 도구 목록 (1차)

| 도구 | 설명 | 인자 | 권한 | 재사용 |
|---|---|---|---|---|
| `get_portfolio_report` | 평가액·손익·비중·집중도·상한 점검 | 없음 | 읽기 | `build_portfolio_report` |
| `get_balance` | 저장된 잔고 | 없음 | 읽기 | `load_balance` |
| `get_prices` | 최신·직전 가격, 가격 없음 | `tickers?` | 읽기 | `price_overview` |
| `get_news` | 캐시된 뉴스 | `ticker?`, `days`(1–30) | 읽기 | `collect_news(provider=None)` |
| `explain_metric` | 지표 설명(손익률, HHI, 비중 상한 등) | `metric`(열거형) | 읽기(정적 문구) | 신규 |
| `refresh_prices` | Massive 전일 종가 갱신 | `tickers?` | **외부 연결 — 사용자 확인** | 기존 갱신 작업 |
| `refresh_news` | Massive 뉴스 갱신 | `days` | **외부 연결 — 사용자 확인** | 기존 갱신 작업 |
| `open_screen` | 잔고·가격·대시보드·종목 분석 화면으로 안내 | `screen`(열거형) | 읽기 | 신규 |
| `get_chart_analysis` (2026-12-29 추가) | 저장된 일봉의 수익률·이동평균·지지·저항·매물대. 매수·매도 점수는 제외(`docs/done/chart-chat-tool-draft.md`) | `ticker`, `period`(3m·6m·1y·2y) | 읽기 | `analyze` |

- 도구 선언(이름·설명·JSON Schema)은 고정 문자열이다. 사용자 자산이나 티커 목록은 넣지 않는다.
- 티커 인자는 기존 `normalize_ticker`로 검증한다. 문장에서 티커를 고르는 것은 Gemini지만, 실제 보유 여부는 로컬에서 확인한다.
- 뉴스·문서 내용은 Gemini에 들어가지 않으므로 기사 속 지시가 도구 선택에 영향을 줄 수 없다.

## 4. 파일 구성

| 경로 | 내용 |
|---|---|
| `backend/app/tools/registry.py` | `ToolSpec`(이름, 설명, 인자 Pydantic 모델, 권한, 실행 함수), 등록·조회, Gemini 선언 생성 |
| `backend/app/tools/portfolio.py`, `market.py`, `help.py` | 각 도구의 실행 함수(기존 서비스 호출)와 결과 모델 |
| `backend/app/providers/gemini.py` | REST 클라이언트(표준 라이브러리 urllib, 새 의존성 없음). 헤더 `x-goog-api-key`, 타임아웃, 429·오류 처리. 키는 로그·repr에 남기지 않음 |
| `backend/app/agent/orchestrator.py` | 사전 점검 → Gemini 호출 → 검증 → 권한별 실행/확인 대기 → 결과 |
| `backend/app/agent/run_log.py` | 실행 기록 SQLite (`data/private/agent_runs.sqlite3`) |
| `backend/app/api/chat.py` | `POST /api/chat`, `POST /api/chat/confirm`, `GET /api/chat/runs` |
| `frontend/src/pages/Chat.tsx` | 대화, 결과 카드, 외부 연결 확인 카드, 답변별 실행 과정 접기·펼치기 |

## 5. 제한과 오류 처리

- 요청 1건당 Gemini 호출 1회, 도구 호출 최대 3개, 타임아웃 20초.
- 로컬 일일 상한(기본 100회, 설정 가능)으로 무료 한도 소진을 막는다. 429는 "무료 한도 도달"로 안내하고 재시도하지 않는다.
- 등록되지 않은 도구, 잘못된 인자, 금지 권한은 실행하지 않고 기록한다.
- 모델은 `GEMINI_MODEL` 환경변수(기본 `gemini-3.6-flash`, 함수 호출 예제에 쓰인 무료 모델). 모델별 함수 호출 지원과 interactions API 세부 형식은 **첫 승인 호출에서 확인**한다.
- 키가 없거나 무료 한도 초과면 채팅 입력을 막고 이유를 보여 준다. 다른 기능은 그대로 쓸 수 있다.

## 6. 실행 기록

저장: 시각, 채팅 문장(로컬에만), 모델 이름, Gemini가 고른 도구와 인자, 검증 결과, 실행 상태, 소요 시간, 오류 요약. 저장하지 않음: 키, Gemini 원문 응답 전체. 화면의 "실행 과정"은 이 기록으로 그린다.

## 7. 테스트

- 가짜 Gemini 클라이언트로 도구 선택·검증·실행 흐름 테스트. 실제 Gemini 호출 없음.
- **전송 내용 검사**: Gemini 요청 본문에 저장된 잔고의 수량·현금·원가·가격 문자열이 들어가지 않는지 확인.
- 거부 테스트: 없는 도구, 잘못된 인자, 3개 초과 호출, 외부 연결 도구의 확인 없는 실행, 429·타임아웃·키 없음.
- 기존 테스트·Ruff·프런트 빌드.

## 8. 사용자 결정 (2026-11-27)

1. **도구 없는 글 응답:** 표시하되 "자산 데이터 미포함" 배지를 붙인다.
2. **채팅 속 숫자:** 자동으로 가리고 보낸다. 2026-12-29부터 허용한 표현만 남기고 나머지 숫자는 모두 가린다(`docs/done/chat-masking-draft.md`).
   - 통화 금액 → `[금액]`, 수량 → `[수량]`, 퍼센트 → `[비율]`, 그 밖의 숫자 → `[숫자]`
   - 유지: 날짜, 짧은 기간(`7일`, `2주일`), 순위·종목 수(`상위 3개`), 지수 이름, 공시 이름, 52주 고가·저가
   - 말로 쓴 수는 단위나 큰 자릿수가 있을 때만 가린다(`오백만원`).
   - 화면에 "Gemini로 보낸 문장"(가린 결과)을 보여 주고, 원문은 로컬 기록에만 남긴다.
3. **대화 이력:** 최근 3개만 보낸다. 사용자 문장(가린 결과)과 고른 도구 이름만, 결과는 제외.
4. **채팅에서 변경:** 허용하지 않는다. 잔고·상한 변경 요청은 해당 화면으로 안내한다(`open_screen`).

## 9. 구현 순서 (승인 시)

1. 도구 레지스트리와 읽기 도구(가짜 없이 로컬 실행), 결과 모델
2. 숫자 가림 함수와 테스트
3. Gemini REST 클라이언트(가짜 전송 함수로 테스트, 실제 호출 없음)
4. 오케스트레이터: 검증·권한·확인 대기·제한·일일 상한
5. 실행 기록 저장
6. `/api/chat` API와 채팅 화면 연결(데모 모드 포함)
7. 문서·인수인계
8. **별도 승인 후** 실제 Gemini 1회 호출로 요청 형식·모델 확인

## 10. 구현 결과 메모

- 파일: `app/tools/registry.py`, `app/tools/finance.py`(도구 8개), `app/agent/masking.py`, `app/providers/gemini.py`, `app/agent/orchestrator.py`, `app/agent/run_log.py`(`agent_runs.sqlite3`), `app/api/chat.py`, `frontend/src/pages/Chat.tsx`.
- `/api/chat/status`(키 설정 여부·모델·오늘 사용량), `POST /api/chat`, `POST /api/chat/confirm`(외부 도구 승인 → 기존 갱신 작업), `GET /api/chat/runs`.
- 기존 `/api/report`·`/api/news`·갱신 로직을 함수로 분리해 도구와 API가 같은 코드를 쓴다.
- 테스트(가짜 Gemini): Gemini 요청 본문에 저장 잔고 값이 없는지, 숫자 가림, 대화 이력(가린 문장·도구 이름만), 없는 도구·잘못된 인자·3개 초과 거부, 외부 도구 확인 전 미실행·1회용·`confirm: 1` 거부, 데모 모드 차단, 429·500·키 없음·일일 상한, 외부 Origin 거부.
- 화면: 키가 없으면 입력을 막고 이유 표시. 결과 카드 렌더링은 브라우저에서 응답을 가짜로 바꿔 확인했다(실제 Gemini 미사용).
- 첫 실제 호출에서 확인할 것: interactions 요청 필드(`system_instruction`, `input`, `tools`)와 응답 `steps` 형식, 모델 `gemini-3.6-flash`의 함수 호출 지원, 무료 한도. 어긋나면 `gemini.py`의 `build_request`·`parse_response`만 고친다.
- **2026-11-28 실제 호출 1회(사용자 승인):** 합성 문장으로 HTTP 200. 응답 `steps`의 `function_call`(name·arguments 객체)과 `thought` 단계 확인 — 요청·응답 형식이 코드와 일치해 수정 없음. `gemini-3.6-flash`가 함수 호출을 지원하고 `get_portfolio_report`를 골랐다. 무료 한도 수치와 글 응답 형식은 아직 확인하지 않았다. Python 3.14(python.org) 인증서 누락은 사용자 결정으로 공식 `Install Certificates.command`를 실행해 해결했다.
- **2026-12-30 보관 끄기:** 요청에 `store: false`를 추가했다. Interactions API의 기본값은 저장이며 무료 등급은 1일 보관한다. 이 설정은 보관만 끄고, 무료 등급 입력의 서비스 개선 사용 여부는 바꾸지 않는다. 실제 호출로는 아직 확인하지 않았다.
