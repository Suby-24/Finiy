# 차트 분석 채팅 도구 설계안 (2026-12-29, 승인 · 구현됨)

채팅에서 "AAPL 지지선 보여줘", "NVDA 6개월 차트 분석해줘"라고 물으면 저장된 일봉으로 계산한 차트 지표를 카드로 보여 준다. 계산은 기존 `services/chart_indicators.py`를 그대로 쓰고 새 계산은 만들지 않는다.

이미 정한 원칙은 유지한다. Gemini는 도구와 인자만 고르고, 차트 수치는 Gemini에 보내지 않는다(2026-12-03 사용자 결정).

## 1. 승인된 결정 (2026-12-29)

| # | 결정 | 선택 | 이유와 대안 |
|---|---|---|---|
| 1 | 도구 수 | 읽기 도구 1개(`get_chart_analysis`) | 수익률, 이동평균, 지지·저항을 한 번에 보여 주면 충분하다. 지표마다 도구를 나누면 Gemini가 잘못 고를 가능성이 커진다. |
| 2 | 매수 점수와 매수 판정 | 채팅에서 제외 (변경됨 → 2026-12-30, 아래 변경 기록) | "AAPL 살까?"에 "매수 후보" 카드가 나오면 권유로 읽힌다. 다른 종목 표본에서 점수의 효과가 재현되지 않았다. 대안은 분석 화면과 같은 안내문을 붙여 표시하는 것이다. |
| 3 | 지지선 이탈 경고 | 보유 종목이면 표시 | 최근 5거래일 안에 지지선 아래로 마감한 사실만 알린다. 분석 화면과 같은 기준이다. |
| 4 | 일봉 받기 | 채팅에서 제외, 분석 화면으로 안내 | 외부 연결 도구와 확인 카드를 늘리지 않는다. 대안은 확인 카드로 한 종목만 받는 `refresh_bars` 추가다. |
| 5 | 그래프 | 넣지 않음, 분석 화면 링크 | 카드는 수치만 간단히 보여 준다. |

## 2. 도구

```python
# backend/app/tools/chart.py
class ChartArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(description="One US ticker named in the request")
    period: ChartPeriod = Field("1y", description="Window for support and resistance levels")
```

- 이름: `get_chart_analysis`, 권한: `read`
- 설명(Gemini에 보내는 고정 문구): "Show price-chart statistics for one explicit ticker from stored daily bars: period returns, moving averages, support and resistance levels. No buy or sell advice."
- `ticker`는 필수이며 `normalize_ticker`로 검증한다. 종목을 말하지 않은 요청에 보유 종목 전체를 계산하지 않는다.
- `period`는 `3m`, `6m`, `1y`, `2y`만 받는다. 분석 화면과 같다. `3개월`, `1년` 같은 표현은 숫자 가림에서 유지되므로 Gemini가 읽을 수 있다.
- 기간은 지지·저항과 매물대에만 적용된다. 기간별 수익률과 이동평균은 분석 화면처럼 항상 같은 기준으로 계산한다.

`open_screen`의 `screen`에 `analysis`를 추가한다. 지금은 채팅에서 종목 분석 화면으로 안내할 수 없다.

## 3. 결과

도구 결과는 `kind: "chart"`이고 상태는 세 가지다.

| `status` | 조건 | 카드 |
|---|---|---|
| `ok` | 저장된 일봉 있음 | 4절 |
| `no_bars` | 저장된 일봉 없음 | "저장된 일봉이 없습니다. 종목 분석 화면에서 받을 수 있습니다."와 링크 |
| `demo` | 데모 모드 | "데모 모드에서는 종목 분석을 쓸 수 없습니다." |

```json
{
  "kind": "chart",
  "data": {
    "status": "ok",
    "ticker": "AAA",
    "held": true,
    "analysis": {"as_of": "2026-01-02", "period": "1y", "close": "100.00"},
    "support_break": null
  }
}
```

- 위 값은 설명용 합성 예제다. `analysis`는 `ChartAnalysis`에서 그래프용 `series`와 `volume_profile.buckets`를 뺀 것이다.
- `support_break`는 보유 종목만 계산하고, 보유하지 않은 종목은 `null`이다.
- 평단가와 보유 수량은 결과에 넣지 않는다.

## 4. 카드

- 제목: 종목, 종가, 기준일, 보유 여부
- 기간별 수익률: 1주, 1개월, 3개월, 6개월, 1년
- 50일·200일 이동평균과 괴리율
- 지지·저항: 스윙 기준 각 최대 3개. 가격, 현재가와의 거리, 닿은 횟수
- 매물대: 지지·저항 각 최대 3개. 가격대와 거리
- 지지선 이탈 경고: 해당할 때만
- 계산 경고: 일봉이 오래됨, 200일 미만 등. 분석 화면과 같은 문구
- 안내문: "과거 가격·거래량 통계이며 매수·매도 권고가 아닙니다."
- 종목 분석 화면 링크. 현재 주소 형식은 종목을 전달하지 못하므로 화면에서 티커를 다시 골라야 한다.

## 5. 변경 파일

새 의존성, API 경로, DB 변경, 외부 호출은 없다.

| 파일 | 변경 |
|---|---|
| `backend/app/tools/chart.py` | 신규. 인자, 실행 함수, 도구 등록 |
| `backend/app/tools/__init__.py` | 새 도구 등록 |
| `backend/app/tools/finance.py` | `open_screen`에 `analysis` 추가 |
| `backend/tests/test_chart_tool.py` | 신규 |
| `frontend/src/components/ChartResultCard.tsx` | 신규. 카드 |
| `frontend/src/pages/Chat.tsx` | `chart` 결과 연결, 화면 이름 추가 |
| `frontend/src/lib/chartLabels.ts` | 신규. 분석 화면과 카드가 함께 쓰는 기간·수익률·경고 문구 |
| `frontend/src/pages/Analysis.tsx` | 위 문구를 새 파일에서 가져오기 |
| `docs/done/orchestrator-draft.md` | 도구 목록 갱신 |

`backend/app/agent/`는 바꾸지 않는다. 지시문은 이미 매수·매도 권유를 금지한다.

**적정가 작업과의 충돌:** 초안에서는 `types.ts`를 함께 고칠 예정이었다. 결과 타입 `ChartToolResult`를 카드 파일에 두어 겹치는 코드 파일을 없앴다.

## 6. 테스트

합성 일봉과 가짜 Gemini만 쓴다.

- 도구 결과가 같은 일봉의 `GET /api/chart/{ticker}` 값과 일치
- `series`와 `buckets`가 결과에 없음
- 기간 인자가 지지·저항 계산에 반영됨
- 일봉 없음, 데모 모드
- 보유 종목만 지지선 이탈 표시. 평단가와 수량은 결과에 없음
- 잘못된 티커와 기간, 티커 누락, 정의되지 않은 인자 거부
- 채팅 전체 흐름에서 종가·지지선 값이 Gemini 전송 내용에 없음. 다음 메시지의 대화 이력도 확인
- 전체 백엔드 테스트, Ruff, 화면 빌드
- 임시 폴더의 합성 일봉으로 카드 화면 확인(정상, 일봉 없음)

실제 Gemini가 이 도구를 맞게 고르는지는 별도 승인을 받아 확인한다. 2026-12-29에는 Gemini가 시간 초과와 HTTP 503으로 응답하지 않았다.

**구현 결과(2026-12-29):** 새 테스트 14개를 포함한 백엔드 테스트 611개, Ruff, 화면 타입 검사와 빌드가 통과했다. 임시 폴더의 합성 일봉과 가짜 Gemini로 정상, 지지선 이탈, 일봉 없음, 분석 화면 이동 카드를 확인했고 값이 분석 화면 API와 일치했다.

## 7. 제외

매수·매도 점수, 매도 가격 기준, ATR 등 참고 지표, 여러 종목 비교, 그래프, 분석 화면 안 채팅(사용자 보류).

## 변경 기록

- 2026-12-30 사용자 승인: 채팅에서 매수 점수를 빼기로 한 결정을 바꿨다. "사야 할까" 같은 질문을 거절만 하고, 점수가 있는데도 없다고 답했기 때문이다.
  - `get_buy_score`(`backend/app/tools/buy_score.py`)가 종목 분석 화면과 같은 매수 점수와 판정을 카드로 보여 준다. 매도 점수는 넣지 않는다. 점수는 Gemini에 보내지 않고, 카드에 과거 모의실험에서 SPY 보유보다 수익이 낮았다는 안내를 붙인다.
  - 매수·매도 여부를 물으면 거절하지 않고 종합 분석, 차트, 재무 카드를 띄우게 했다(`orchestrator.py` 지시문). AI는 SEC 연간 수치만 요약하고 사라거나 팔라고 말하지 않는다.
  - `get_chart_analysis`와 `get_combined_analysis`의 결과에는 지금처럼 매수 점수를 넣지 않는다.
- 2026-12-30 사용자 승인: 회사를 분석하는 채팅 답변의 맨 위에 **주가 카드**를 항상 붙인다. 종합 분석, 차트, 재무, 재무제표, 매수 점수 도구가 대상이고, Gemini가 고르는 것이 아니라 앱이 붙인다.
  - 계산은 `backend/app/services/stock_price.py`, 조회는 `GET /api/prices/{ticker}`(로컬 자료만). 저장된 가격과 마지막 일봉 중 최근 것을 쓰고, 날짜가 같으면 저장된 가격을 쓴다.
  - 등락은 직전 거래일 종가가 있을 때만 계산한다. 사이에 빠진 날이 있으면 표시하지 않는다. 직접 입력한 가격은 비교 기준으로 쓰지 않는다. 비율은 소수점 2자리(ROUND_HALF_UP).
  - 뉴욕 날짜로 어제까지의 마지막 평일 종가보다 오래됐으면 "최신 종가 받기" 버튼을 보인다. 휴장일은 알지 못하므로 휴장일 다음 날에도 버튼이 나올 수 있다. 누를 때만 기존 `POST /api/prices/refresh`로 티커를 Massive에 보낸다.
  - 무료 요금제는 일 종가만 주므로 카드에 "실시간 아님"을 표시한다. 가격은 Gemini에 보내지 않는다.
- 2026-12-30 사용자 승인: 매도 질문은 자료 카드 대신 내 기준으로 본 의견 카드 하나로 답한다(`review_sell`, `docs/done/sell-review-chat-draft.md`). 매수 질문은 지금처럼 자료 카드로 답한다.
