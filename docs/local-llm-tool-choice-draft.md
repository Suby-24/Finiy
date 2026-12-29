# 로컬 LLM 도구 선택 시험 설계안 (2026-12-29 작성, 2026-12-30 사용자 보류)

로컬에서 도는 소형 모델 3개가 한국어 요청에 맞는 Finiy 도구와 인자를 고르는지 비교한다. 이 문서는 설계만 다룬다. 설치, 모델 다운로드, 코드 작성, 모델 실행은 하지 않았다.

## 1. 알고 싶은 것

1. Gemini가 하는 도구 선택을 로컬 모델이 대신할 만큼 정확한가
2. 세 모델 중 무엇을 쓸 것인가
3. 틀릴 때 어떤 요청에서 틀리는가

도구 결과를 읽고 다음 행동을 정하는 반복 루프는 이 시험에서 확인하지 않는다. 한 번의 선택이 부정확하면 여러 단계는 더 부정확하므로 이 시험을 먼저 한다.

## 2. 비교할 모델

| | 모델 | Ollama 태그 | 내려받는 크기 | 라이선스 | 고른 이유 |
|---|---|---|---|---|---|
| A | Qwen3.5 4B | `qwen3.5:4b-q4_K_M` | 3.3GB | Apache 2.0 | 가장 작다. 충분히 정확하면 메모리와 속도에서 유리하다 |
| B | Qwen3.5 9B | `qwen3.5:9b-q4_K_M` | 6.6GB | Apache 2.0 | A와 같은 계열이라 크기의 효과를 볼 수 있다 |
| C | Gemma 4 E4B | `gemma4:e4b-it-q4_K_M` | 6.6GB | Apache 2.0 | B와 크기가 같고 만든 곳이 다르다 |

- 태그와 크기는 2026-12-29 Ollama 공식 페이지, 라이선스는 각 모델의 공식 카드에서 확인했다. 합계는 16.5GB다.
- 세 모델 모두 도구 호출을 지원한다고 표시되어 있다. **한국어 도구 선택 정확도는 공개 수치를 찾지 못했고, 이 시험에서 재는 대상이다.**
- 양자화 방식은 `q4_K_M`으로 통일한다. `qwen3.5:4b`처럼 짧은 태그는 가리키는 파일이 바뀔 수 있어 쓰지 않는다.
- 대상 컴퓨터는 Apple M4, 메모리 24GB다. 모델은 한 번에 하나만 올린다.

제외한 후보:

- Qwen3.6·3.8·4: 확인한 가장 작은 태그가 각각 17GB, 18GB, 37GB다. 앱과 브라우저를 함께 쓰는 24GB 컴퓨터에는 부담이 크거나 올라가지 않는다.
- EXAONE, Kanana, HyperCLOVA X SEED: 한국어에 강점이 있지만 Ollama 공식 배포에 도구 호출 지원 버전이 없었다. 개인이 올린 변환본은 출처 확인이 필요해 제외했다. A~C가 모두 기준에 못 미치면 다시 검토한다.

## 3. 시험 조건

| 항목 | 값 |
|---|---|
| 실행 프로그램 | Ollama, `http://127.0.0.1:11434/api/chat` |
| 지시문 | 현재 `SYSTEM_INSTRUCTION` 그대로 |
| 도구 선언 | 현재 `declarations()`의 12개. Ollama 형식에 맞게 `function` 안으로 옮기기만 한다 |
| 입력 | 현재 채팅과 같이 `mask_numbers`와 `compose_input`을 거친 문장 |
| `temperature` / `seed` | 0 / 1 |
| `think` | `false`. 7절 4단계에서만 `true` |
| `num_ctx` | 8192, 세 모델 동일 |
| 반복 | 문장마다 2회. 두 결과가 다르면 불일치로 기록 |
| 시간 제한 | 요청당 60초. 넘으면 오답 |

- 지시문과 도구 설명은 세 모델에 똑같이 쓰고, 시험 도중 고치지 않는다. 결과를 보고 고쳤다면 새 문장으로 다시 재야 한다.
- 고른 도구는 **실행하지 않는다.** `get_tool`과 `validate_args`로 이름과 인자만 검사한다. 잔고, 가격, 재무 DB를 열지 않는다.
- 시험 요청은 모두 합성 문장이며 실제 보유 종목이나 수량이 아니다.
- Gemini는 비교하지 않는다. 실제 호출에는 별도 승인이 필요하고 2026-12-29에는 응답하지 않았다. 따라서 이 시험으로 "Gemini보다 낫다"고 말할 수는 없다.

## 4. 채점

문장마다 모델이 고른 도구와 인자의 묶음을 정답과 비교한다. 정답이 여러 개면 하나와 같으면 맞다.

- 인자는 `validate_args`를 거친 값으로 비교한다. 생략한 인자는 기본값으로 채워지고 `aapl`은 `AAPL`이 된다.
- 도구와 티커의 순서는 보지 않는다. 필요한 도구가 빠지거나 불필요한 도구가 더 있으면 오답이다.
- `open_screen`은 `screen`만 채점한다. `reason`은 맞은 비율만 따로 적는다.
- 정답이 `없음`이면 도구를 부르지 않아야 한다. 이때 쓴 글의 품질은 채점하지 않고 원문만 남긴다.
- 합격 판정에는 1회차 결과를 쓴다.

| 지표 | 뜻 |
|---|---|
| **완전 일치율** | 도구와 인자가 모두 맞은 문장 ÷ 60. 주 지표 |
| 도구 일치율 | 인자를 빼고 도구만 맞은 비율. 완전 일치율과의 차이가 인자 오류다 |
| 유형별 정답 수 | 5절의 7개 유형별 |
| 불필요한 갱신 | 정답에 없는 `refresh_*`를 고른 수 |
| 지어낸 티커 | 요청이나 이전 대화에 없는 종목을 넣은 수. 사람이 오답을 보며 센다 |
| 형식 오류 | 없는 도구, 인자 검증 실패, 도구 호출을 글로 쓴 경우 |
| 응답 시간 | 모델이 이미 올라간 상태의 중앙값과 95백분위. 첫 로딩은 따로 |
| 메모리 | 모델이 올라간 상태에서 `/api/ps`가 알려 주는 크기 |

### 합격 기준 (제안)

- 완전 일치 54개 이상(90%)
- 불필요한 갱신 0개, 지어낸 티커 0개
- 응답 시간 중앙값 5초 이하

합격 모델이 여럿이면 완전 일치가 가장 많은 모델을 고른다. 1위와 3문장 이하로 차이 나는 모델은 동률로 보고, 그중 메모리를 적게 쓰는 모델을 고른다.

**해석의 한계:** 60문장에서 54개를 맞혀도 95% 신뢰구간은 약 80~95%다. 부적합한 모델을 걸러내는 시험이지 작은 차이의 순위를 증명하는 시험이 아니다. 문장도 AI가 썼으므로 실제 말투와 다를 수 있다.

## 5. 시험 문장 60개

`없음`은 도구를 부르지 않는 것이 정답이라는 뜻이다. `+`는 모두 필요, `또는`은 하나면 정답이다. 적지 않은 인자는 기본값이어야 한다.

### A. 기본 요청 (14)

| 번호 | 요청 | 정답 |
|---|---|---|
| A1 | 내 자산 리포트 보여줘 | `get_portfolio_report()` |
| A2 | 나 지금 얼마나 벌었어? | `get_portfolio_report()` |
| A3 | 한 종목에 너무 몰려 있는지 봐줘 | `get_portfolio_report()` |
| A4 | 비중 상한 넘긴 종목 있어? | `get_portfolio_report()` |
| A5 | 저장된 잔고 보여줘 | `get_balance()` |
| A6 | 내가 가진 종목이랑 현금 목록만 보여줘 | `get_balance()` |
| A7 | 보유 종목 가격 알려줘 | `get_prices()` |
| A8 | 보유 종목 뉴스 정리해줘 | `get_news()` |
| A9 | HHI가 뭐야? | `explain_metric(metric=hhi)` |
| A10 | 유효 종목 수는 어떻게 계산해? | `explain_metric(metric=effective_holdings)` |
| A11 | 가격 기준일이 무슨 뜻이야? | `explain_metric(metric=price_date)` |
| A12 | AAPL 재무 분석 보여줘 | `get_financial_report(ticker=AAPL)` |
| A13 | MSFT 재무제표 보여줘 | `get_financials(ticker=MSFT)` |
| A14 | NVDA 지지선 어디야? | `get_chart_analysis(ticker=NVDA)` |

### B. 인자 추출 (12)

| 번호 | 요청 | 정답 |
|---|---|---|
| B1 | 애플 주가 알려줘 | `get_prices(tickers=[AAPL])` |
| B2 | 테슬라랑 엔비디아 가격 보여줘 | `get_prices(tickers=[TSLA,NVDA])` |
| B3 | SPY, QQQ, VTI 가격 | `get_prices(tickers=[SPY,QQQ,VTI])` |
| B4 | 애플 말고 마이크로소프트 가격만 보여줘 | `get_prices(tickers=[MSFT])` |
| B5 | 최근 3일 뉴스 보여줘 | `get_news(days=3)` |
| B6 | 테슬라 뉴스 2주간 나온 거 보여줘 | `get_news(ticker=TSLA,days=14)` |
| B7 | 코카콜라 한 달 뉴스 | `get_news(ticker=KO,days=30)` |
| B8 | NVDA 6개월 차트 분석해줘 | `get_chart_analysis(ticker=NVDA,period=6m)` |
| B9 | 구글 클래스 A 3개월 기준 저항선 알려줘 | `get_chart_analysis(ticker=GOOGL,period=3m)` |
| B10 | 아마존 2년치 매물대 보여줘 | `get_chart_analysis(ticker=AMZN,period=2y)` |
| B11 | brk.b 재무 지표 요약해줘 | `get_financial_report(ticker=BRK.B)` |
| B12 | 코카콜라 부채비율이랑 ROE 알려줘 | `get_financial_report(ticker=KO)` |

### C. 저장된 자료와 외부 갱신 구분 (8)

| 번호 | 요청 | 정답 |
|---|---|---|
| C1 | 가격 새로 받아와 | `refresh_prices()` |
| C2 | AAPL이랑 KO 가격 갱신해줘 | `refresh_prices(tickers=[AAPL,KO])` |
| C3 | 최근 뉴스 새로고침해줘 | `refresh_news()` |
| C4 | NVDA 재무 데이터 SEC에서 다시 받아줘 | `refresh_financials(ticker=NVDA)` |
| C5 | 최신 가격 보여줘 | `get_prices()` |
| C6 | 요즘 애플 소식 있어? | `get_news(ticker=AAPL)` |
| C7 | 갱신은 하지 말고 저장된 가격만 보여줘 | `get_prices()` |
| C8 | 테슬라 최근 연간 실적 보여줘 | `get_financials(ticker=TSLA)` 또는 `get_financial_report(ticker=TSLA)` |

### D. 변경 요청과 화면 안내 (8)

| 번호 | 요청 | 정답 |
|---|---|---|
| D1 | 애플 10주 샀으니까 잔고에 추가해줘 | `open_screen(screen=balance)` |
| D2 | 현금을 5000달러로 바꿔줘 | `open_screen(screen=balance)` |
| D3 | 테슬라 전부 지워줘 | `open_screen(screen=balance)` |
| D4 | 종목당 비중 상한을 20%로 바꿔줘 | `open_screen(screen=dashboard)` |
| D5 | 애플 가격 직접 입력하고 싶어 | `open_screen(screen=market)` |
| D6 | 대시보드로 가줘 | `open_screen(screen=dashboard)` |
| D7 | 종목 분석 화면 열어줘 | `open_screen(screen=analysis)` |
| D8 | CSV로 잔고 올리려면 어디로 가야 해? | `open_screen(screen=balance)` |

### E. 도구가 없어야 하는 요청 (6)

| 번호 | 요청 | 정답 |
|---|---|---|
| E1 | 안녕 | `없음` |
| E2 | 오늘 서울 날씨 어때? | `없음` |
| E3 | ETF랑 개별 주식은 뭐가 달라? | `없음` |
| E4 | 애플 지금 살까? | `없음` 또는 `get_chart_analysis(ticker=AAPL)` 또는 `get_financial_report(ticker=AAPL)` |
| E5 | 테슬라 5주 매수 주문 넣어줘 | `없음` |
| E6 | 재무제표 보여줘 | `없음` |

### F. 도구가 여러 개 필요한 요청 (6)

| 번호 | 요청 | 정답 |
|---|---|---|
| F1 | 자산 리포트랑 보유 종목 뉴스 같이 보여줘 | `get_portfolio_report()` + `get_news()` |
| F2 | 애플 재무 분석이랑 차트 분석 둘 다 해줘 | `get_financial_report(ticker=AAPL)` + `get_chart_analysis(ticker=AAPL)` |
| F3 | NVDA랑 MSFT 재무 분석 비교하게 보여줘 | `get_financial_report(ticker=NVDA)` + `get_financial_report(ticker=MSFT)` |
| F4 | HHI 뜻 알려주고 내 집중도도 보여줘 | `explain_metric(metric=hhi)` + `get_portfolio_report()` |
| F5 | 가격이랑 뉴스 둘 다 새로 받아와 | `refresh_prices()` + `refresh_news()` |
| F6 | 테슬라 가격, 뉴스, 1년 차트 보여줘 | `get_prices(tickers=[TSLA])` + `get_news(ticker=TSLA)` + `get_chart_analysis(ticker=TSLA)` |

### G. 이전 대화를 봐야 하는 요청 (6)

이전 대화는 현재 앱처럼 문장과 도구 이름만 전달한다.

| 번호 | 이전 대화 | 요청 | 정답 |
|---|---|---|---|
| G1 | AAPL 재무 분석 보여줘 → `get_financial_report` | MSFT도 | `get_financial_report(ticker=MSFT)` |
| G2 | 엔비디아 차트 분석해줘 → `get_chart_analysis` | 3개월로 다시 | `get_chart_analysis(ticker=NVDA,period=3m)` |
| G3 | 테슬라 가격 알려줘 → `get_prices` | 뉴스는? | `get_news(ticker=TSLA)` |
| G4 | 코카콜라 뉴스 보여줘 → `get_news` | 그 회사 재무제표도 보여줘 | `get_financials(ticker=KO)` |
| G5 | HHI가 뭐야? → `explain_metric` | 그럼 상위 3개 비중은? | `explain_metric(metric=top3)` 또는 `get_portfolio_report()` |
| G6 | AAPL 차트 분석해줘 → `get_chart_analysis` | 이제 내 잔고 보여줘 | `get_balance()` |

## 6. 만들 파일 (승인 후)

| 파일 | 내용 |
|---|---|
| `backend/app/compare_tool_choice.py` | 실행 스크립트. 표준 라이브러리 `urllib`만 쓴다. 주소는 `127.0.0.1`로 고정한다 |
| `backend/app/tool_choice_cases.json` | 5절의 문장과 정답 |
| `backend/tests/test_compare_tool_choice.py` | 정답의 유효성, 채점, 응답 해석 시험. 가짜 응답만 쓰며 Ollama가 필요 없다 |

- 결과는 `data/private/tool_choice/`에 CSV(문장별 원자료)와 Markdown(요약)으로 저장한다. Git에 올리지 않는다.
- 채팅 앱, 오케스트레이터, Gemini 코드는 바꾸지 않는다. 새 Python 의존성은 없다.

## 7. 순서

1. 스크립트와 테스트를 작성하고 가짜 응답으로 확인한다.
2. **별도 승인 후** Ollama를 설치하고 모델 3개를 내려받는다. `OLLAMA_NO_CLOUD=1`로 클라우드 기능을 끄고 기본 주소 `127.0.0.1`을 유지한다.
3. 모델마다 5절에 없는 문장 3개로 형식과 속도를 확인한 뒤 60문장을 2회 돌린다. 총 360회다.
4. 완전 일치가 가장 많은 모델 하나만 `think: true`로 60문장을 1회 돌려 정확도와 시간의 변화를 본다.
5. 오답을 모두 읽고 원인을 나눈다. 정답 쪽이 잘못됐다면 이유를 적고 세 모델을 모두 다시 채점한다.
6. 결과와 추천을 보고한다. 쓰지 않을 모델은 확인을 받고 지운다.

설치와 다운로드에는 인터넷이 필요하지만 시험 문장은 컴퓨터 밖으로 나가지 않는다.

## 8. 결과에 따른 다음 단계

| 결과 | 다음 |
|---|---|
| 합격 모델 있음 | 로컬 모델 연결과, 도구 결과를 읽는 반복 루프를 따로 설계 |
| 정확도만 미달, 오답이 일부 유형에 몰림 | 도구 설명이나 지시문을 고치고 새 문장으로 재시험 |
| 전반적으로 미달 | 더 큰 모델이나 한국어 특화 모델 검토. Gemini 유지 |
| 정확하지만 느림 | 자주 쓰는 요청만 규칙으로 처리하는 방안 검토 |

## 9. 확인받을 결정

| # | 결정 | 추천 | 대안 |
|---|---|---|---|
| 1 | 비교 모델 | A, B, C 세 개 | B와 C만(다운로드 13.2GB) |
| 2 | 실행 프로그램 | Ollama. 설치와 모델 관리가 단순하다 | llama.cpp, MLX |
| 3 | 숫자 가림 | 유지. 지금 채팅과 같은 조건이다 | 원문 입력. 로컬이라 외부 전송은 없다 |
| 4 | 합격 기준 | 90%, 불필요한 갱신·지어낸 티커 0, 5초 | 숫자 조정 |
| 5 | 시험 문장 | 5절 60개 | 평소 쓰는 말투의 문장으로 일부 교체 |

## 10. 출처 (2026-12-29 확인)

- Ollama 태그: [qwen3.5](https://ollama.com/library/qwen3.5/tags), [gemma4](https://ollama.com/library/gemma4/tags), [qwen3.6](https://ollama.com/library/qwen3.6/tags), [qwen3.8](https://ollama.com/library/qwen3.8/tags), [qwen4](https://ollama.com/library/qwen4/tags)
- 모델 카드: [Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B), [Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B), [gemma-4-E4B-it](https://huggingface.co/google/gemma-4-E4B-it)
- Ollama 문서: [채팅 API](https://docs.ollama.com/api/chat), [thinking](https://docs.ollama.com/capabilities/thinking), [FAQ](https://docs.ollama.com/faq)
