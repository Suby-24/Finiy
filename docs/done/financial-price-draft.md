# 재무 분석 주가 설계안: 일봉 종가 사용 (2026-12-30, 승인 · 구현됨)

구현 전에는 재무 분석 탭의 PER·PBR·P/FCF, 가격 점수, 가격 범위 비교가 따로 저장된 주가(`prices` 표)만 썼다. 가격 화면은 보유 종목만 갱신하므로, 보유하지 않은 종목은 일봉을 받아도 이 항목이 비어 있었다. 이제 저장된 주가와 일봉의 마지막 종가 중 날짜가 더 늦은 쪽을 쓴다. 아래 표의 "현재"는 구현 전 동작이다.

외부 호출과 의존성은 늘지 않는다. DB 구조, 점수 공식, 가격 범위 계산도 바꾸지 않는다.

## 1. 승인된 결정 (2026-12-30, 결정 1은 B)

| # | 결정 | 추천 | 이유와 대안 |
|---|---|---|---|
| 1 | 저장된 주가와 일봉이 모두 있을 때 | **날짜가 더 늦은 쪽(B)** | 아래 비교 참고. 대안은 저장된 주가가 없을 때만 일봉을 쓰는 것(A)이다. |
| 2 | 두 날짜가 같을 때 | 저장된 주가 | 사용자가 직접 입력한 가격을 유지한다. |
| 3 | 출처 표시 | 응답에 `price_source` 추가, 화면에 출처와 날짜 표시 | 재무 탭의 주가가 가격 화면의 주가와 다를 수 있다. |
| 4 | 일봉 종가를 `prices` 표에 저장할지 | 저장하지 않음 | 자산 평가액, 비중, 조절안에 영향을 주지 않는다. |

### 결정 1 비교

| 상황 | 현재 | A: 없을 때만 | B: 더 늦은 날짜 |
|---|---|---|---|
| 저장된 주가 없음, 일봉 있음 | 계산 안 함 | 일봉 종가 | 일봉 종가 |
| 저장된 주가가 공시일보다 오래됨, 일봉은 최신 | 계산 안 함 | 계산 안 함 | 일봉 종가 |
| 저장된 주가가 한 달 전, 일봉은 최신 | 한 달 전 주가 + 경고 | 한 달 전 주가 + 경고 | 일봉 종가 |
| 저장된 주가가 더 최신이거나 같은 날짜 | 저장된 주가 | 저장된 주가 | 저장된 주가 |
| 둘 다 없음 | 계산 안 함 | 계산 안 함 | 계산 안 함 |

A는 채팅으로 주가를 한 번 받은 뒤 일봉만 갱신하면 오래된 주가에 계속 묶인다. B는 이 문제가 없다.

B는 보유 종목에도 적용된다. 단독 재무 분석에 저장된 주가를 유지하기로 한 기존 결정이 바뀌며, 기존 테스트 1개의 기대값도 바꿔야 한다. A는 기존 결정과 테스트를 그대로 둔다.

## 2. 변경 파일

| 파일 | 변경 |
|---|---|
| `backend/app/services/daily_bars.py` | `BarClose`와 `latest_close()` 추가 |
| `backend/app/services/financial_report.py` | `_quote()` 추가, `report()`에서 사용, 응답에 `price_source` 추가, 문구 2개 수정 |
| `backend/app/services/combined.py` | 같은 모양의 `Close`를 지우고 `BarClose` 사용. 동작은 그대로 |
| `frontend/src/api/types.ts` | `FinancialReport.price_source` 추가 |
| `frontend/src/components/FinancialAnalysis.tsx` | 주가 옆에 출처 표시 |
| `frontend/src/components/CombinedAnalysis.tsx` | 재무 탭과 주가가 다를 수 있다는 안내 수정 |
| `docs/development.md` | 재무 분석의 주가 설명 갱신 |

## 3. 함수

```python
# daily_bars.py
class BarClose(NamedTuple):
    price_date: date
    price: Decimal
    source: Literal["daily_bar"] = "daily_bar"

def latest_close(db_path: Path, ticker: str) -> BarClose | None:
    bars = load_bars(db_path, ticker)
    return BarClose(bars[-1].bar_date, bars[-1].close) if bars else None

# financial_report.py (B 기준)
def _quote(cfg, ticker):
    """Newer of the stored price and the last daily close; the stored price wins a tie."""
    stored, bar = latest_price(cfg.market_db, ticker), latest_close(cfg.market_db, ticker)
    if stored and bar:
        return bar if bar.price_date > stored.price_date else stored
    return stored or bar
```

A를 고르면 `_quote()`의 본문은 `return latest_price(...) or latest_close(...)`가 된다.

## 4. API

- 경로는 그대로다. `GET /api/financials/{ticker}` 응답에 `price_source`가 추가된다.
- 값은 `massive`, `manual`, `demo`, `daily_bar` 중 하나이며 주가가 없으면 `null`이다.
- 채팅의 `get_financials`와 `get_financial_report`도 같은 함수를 쓰므로 함께 바뀐다. Gemini에 보내는 항목은 늘지 않는다.
- 종합 분석의 계산과 응답은 바뀌지 않는다.

## 5. 검증 규칙

- 주가 날짜가 공시일보다 이르면 배수를 계산하지 않는 규칙, 7일 경고, 복수 종목 코드·주식분할 보류를 일봉 종가에도 그대로 적용한다.
- 일봉은 분할 조정 가격이다. 받은 뒤에 분할이 생기면 다시 받을 때까지 옛 기준으로 남는다. 저장된 주가에도 있는 한계이며 이번에 새 분할 감지는 넣지 않는다.
- 반올림은 바꾸지 않는다. 종가는 저장된 값 그대로 쓴다.
- 일봉 파일이나 표가 없으면 지금처럼 주가 없음으로 처리한다.

## 6. 화면 문구

| 위치 | 현재 | 변경 |
|---|---|---|
| 재무 분석 하단 | `저장 주가 $20 (날짜)` | `주가 $20 (날짜, 일봉 종가)`. 출처는 `Massive 전일 종가`, `직접 입력`, `데모(합성)`, `일봉 종가` |
| 주가 없음 경고 | 저장된 주가가 없어 가치평가 배수를 계산하지 않았습니다. | 저장된 주가와 일봉이 없어 가치평가 배수를 계산하지 않았습니다. 기술적 분석 탭에서 일봉을 받으세요. |
| 가격 범위 경고 | 저장된 주가가 실적 기준일보다 오래되어 비교하지 않았습니다. | 주가가 실적 기준일보다 오래되어 비교하지 않았습니다. |
| 종합 분석 안내 | 종합 탭은 일봉 종가를 사용하므로 저장 주가를 쓰는 재무 탭과 다를 수 있습니다. | 종합 탭은 일봉 종가만 사용합니다. 재무 탭은 저장된 주가가 더 최신이거나 날짜가 같으면 그 주가를 씁니다. |

A를 고르면 마지막 문구는 "재무 탭은 저장된 주가가 있으면 그 주가를 씁니다."로 한다.

## 7. 테스트 (합성 데이터, 임시 DB)

- 일봉만 있음: 배수와 가격 범위 비교가 계산되고 `price_source`가 `daily_bar`
- 결정 1 표의 나머지 상황과 같은 날짜의 직접 입력 가격
- 공시일보다 오래된 일봉, 7일이 지난 일봉, 주식분할, 복수 종목 코드
- 재무 조회 뒤 `prices` 표가 그대로인지 확인
- 종합 분석 기존 테스트 유지. B이면 `test_close_and_filing_dates` 마지막 줄의 기대값만 일봉 종가로 변경
- 전체 pytest, Ruff, 화면 빌드, 합성 데이터로 미보유 종목 화면 확인

## 8. 사전 확인 결과

임시 사본에서 백엔드 부분만 시험했다. 저장소 코드는 바꾸지 않았고 사본은 삭제했다.

- 결정 1 표의 다섯 상황이 모두 표와 같게 나왔다.
- A: 기존 테스트 754개 통과.
- B: 753개 통과, 1개 실패. 실패한 테스트는 재무 탭이 저장된 주가를 유지하는지 확인하는 `test_close_and_filing_dates`다.
- 합성 자료에 지표가 부족해 가격 점수 값은 나오지 않았다. 가격 점수와 화면은 아직 확인하지 않았다.

## 9. 구현 결과 (2026-12-30)

- 추천안대로 구현했다. 기존 테스트 1개의 기대값을 바꾸고 8개를 추가해 전체 762개가 통과했다. Ruff와 화면 빌드도 통과했다.
- 합성 데이터를 넣은 화면에서 미보유 종목의 배수와 가격 점수, 주가 출처, 주가가 없을 때의 안내, 종합 분석 안내를 확인했다.
- 실제 종목으로는 확인하지 않았다.

## 10. 제외

관심 종목 목록 저장, 가격 화면에 미보유 종목 추가, 자산 평가에 일봉 사용, 새 외부 호출, 분할 자동 감지.
