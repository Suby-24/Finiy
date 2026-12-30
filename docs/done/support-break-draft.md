# 지지선 이탈 경고 설계 (2026-12-13 승인, 구현됨)

사용자가 정한 규칙의 결과이며 투자 권고가 아니다. 매수·매도는 사용자가 직접 한다.

## 1. 배경과 확정 사항 (2026-12-13 사용자 결정)

- 매매 모의실험(`docs/done/trade-sim-draft.md`)에서 매도 점수 70 기준 매도는 비교한 매도 규칙 가운데 성적이 가장 낮았다. 지지선 이탈 매도가 가장 나았다(표본에 따라 차이 있음).
- 화면의 보유 종목 매도 판정을 **지지선 이탈 경고**로 바꾼다.
- 기준 지지선: **최근 5거래일 이탈**. 화면에는 매수일 기록이 없어 모의실험처럼 매수 때의 지지선을 고정할 수 없다.
- 매도 점수: 판정 배지는 없애고 **숫자만 참고로 남긴다**.
- 매도 가격 표: **그대로 둔다**(매도 검토 가격 줄 포함).

## 2. 판정 규칙

- 최근 5거래일(마지막 일봉 포함) 각각에 대해:
  - 그 전날까지의 일봉 252개로 C1과 같은 방식(`swing_levels`)을 써서, 전날 종가 아래의 가장 가까운 스윙 지지선을 구한다.
  - 그날 종가가 그 지지선보다 낮으면 그날을 이탈일로 본다.
- 이탈이 여러 날이면 가장 최근 날을 보여 준다.
- 전날 기준 지지선이 없으면 그날은 판정하지 않는다. 52주 최저가로 대신하지 않는다. 52주 신저가는 기존 E1 경고가 따로 보여 준다.
- 전날까지 일봉이 252개 미만이면 그날은 판정하지 않는다.
- 모의실험과의 차이:
  - 모의실험은 매수 때 지지선을 고정한다.
  - 화면은 매일 전날 기준 지지선을 다시 구한다. 주가가 오르면 지지선도 따라 올라가므로 경고가 조금 더 자주 뜰 수 있다.
  - 이탈 6거래일째부터는 경고가 사라진다. 모의실험은 이탈 다음 날 시가에 판다.

## 3. 코드

### 백엔드

- `backend/app/schemas/signal.py`

  ```python
  class SupportBreak(BaseModel):
      """A close below the nearest swing support seen the day before (docs/done/support-break-draft.md)."""

      break_date: date
      support: Decimal  # nearest swing support below the previous close, from the 252 bars before
      close: Decimal  # the close that fell below it
      below_pct: Decimal  # (close / support - 1) * 100, 2 places, negative
  ```

- `backend/app/services/sell_price.py`

  ```python
  BREAK_LOOKBACK = 5  # trading days, the last bar included

  def recent_support_break(bars: Sequence[DailyBar]) -> SupportBreak | None:
      """Most recent close in the last 5 bars below the support seen the day before. `bars` oldest first."""
  ```

  같은 모듈에 지지선·매도 가격 계산이 이미 있어서 여기에 둔다. 새 의존성은 없다.

- `GET /api/signal/{ticker}` 응답에 `support_break`를 추가한다.
  - 보유 종목: `SupportBreak` 또는 `null`(이탈 없음).
  - 비보유 종목: 항상 `null`.
  - `sell_score`·`sell_verdict` 필드는 그대로 둔다(API 호환). 화면만 판정으로 쓰지 않는다.

### 화면

- `frontend/src/api/types.ts`: `SupportBreak` 타입과 `SignalResponse.support_break`를 추가한다.
- `frontend/src/pages/Analysis.tsx` `SignalCard`(보유 종목만):
  - 이탈이 있을 때: `지지선 이탈` 경고 배지와 함께 "2026-12-10 종가 $95.20 < 지지 $97.00 (−1.86%)" 형식으로 보여 준다.
  - 이탈이 없을 때: `해당 없음` 배지.
  - 그 뒤에 `매도 점수 72.5 (참고)`를 흐린 글씨로, 배지 없이 보여 준다.
  - 판정 설명 문구: "지지선 이탈: 최근 5거래일 안에 종가가 전날 기준 가장 가까운 지지선 아래로 내려감. 매도 점수는 참고값이며 모의실험에서 매도 기준으로 쓴 성적이 낮았습니다."
- 매도 가격 표는 바꾸지 않는다.

## 4. 테스트 (합성 일봉, 외부 호출 없음)

- `backend/tests/test_sell_price.py`
  - 오늘 이탈.
  - 3거래일 전 이탈(날짜·지지선·종가·비율 확인).
  - 6거래일 전 이탈은 `None`.
  - 지지선이 없으면 `None`.
  - 일봉이 253개 미만이면 `None`.
  - 여러 날 이탈하면 가장 최근 날.
- `backend/tests/test_api_signal.py`
  - 보유 종목은 `support_break` 키가 있다.
  - 비보유 종목은 `null`이다.
- 전체 pytest, Ruff, 프론트엔드 타입 검사·빌드.

## 5. 문서

- `docs/done/signal-score-draft.md`에 화면 매도 판정 변경을 한 줄 추가한다.
- `docs/architecture.md`의 6e 설명과 `README.md`·`README.en.md`의 매도 점수 문장을 같은 내용으로 고친다.
