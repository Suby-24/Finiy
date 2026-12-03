# 매수·매도 판단 기준 조사 (설계 참고용)

작성: 2026-12-03, Claude Code. 매수·매도 판단 기능(보류 중)을 설계하기 전에 널리 쓰이는 규칙·프로그램이 어떤 기준과 수치를 쓰는지 정리했다. **AI 조사 결과이며 사용자가 승인한 기준이 아니다.** 투자 조언도 아니다.

검증 표시: **원문** = 공식 페이지에서 직접 확인, **2차** = 검색 요약·리뷰·블로그에서 확인(원문 대조 필요).

## 1. 세 계열

| 계열 | 답하는 질문 | 필요한 데이터 | Finiy에서 지금 계산 가능 |
|---|---|---|---|
| 추세·모멘텀 | 지금 사도 되나, 언제 팔까 | 일봉(가격·거래량) | 가능 (Massive 무료 일봉) |
| 가치 평가 | 무엇을, 얼마 이하에 살까 | 재무제표(EPS·장부가·현금흐름) | 불가 (무료 재무 데이터 미확인, 6c) |
| 위험 관리 | 얼마나 사고, 언제 손절·정리할까 | 일봉·보유 비중 | 가능 |

## 2. 추세·모멘텀 규칙

| 규칙 | 기준 수치 | 근거 | 검증 | 반론·주의 |
|---|---|---|---|---|
| 가격 vs 10개월 이동평균 (Faber 2007) | 월말 종가 > 10개월 SMA면 보유, 아래면 현금 | 1973–2011 리뷰: 최대 낙폭 −46% → −9.56%, 샤프 0.39 → 0.73, 변동성 10.14% → 7.00% | 2차 | 2008–2012 갱신에서 낙폭이 커짐. 영구 포트폴리오 비교에서는 이점 작음 |
| 이동평균·박스권 돌파 (Brock·Lakonishok·LeBaron 1992) | 가격이 이동평균(1–200일 조합) 위·아래, 1% 밴드 | 다우지수 1897–1986: 매수 신호 뒤 수익이 매도 신호 뒤보다 높고 변동성 낮음 | 2차 | 거래비용이면 이익이 상쇄(Bessembinder & Chan 1998). 데이터 스누핑 보정 필요(Sullivan·Timmermann·White 1999) |
| 시계열 모멘텀 (Moskowitz·Ooi·Pedersen 2012) | 지난 12개월 초과수익 > 0 이면 보유(롱) | 선물 58종 모두에서 12개월 모멘텀 수익이 양(+) | 2차 | 개별 주식이 아닌 선물·자산군 대상 |
| 상대 모멘텀 (Jegadeesh·Titman 1993) | 지난 3–12개월 수익 상위 매수, 하위 매도 | 약 월 1% 수익(1999 후속 논문 기술) | 2차(수치 미확인) | 여러 종목 비교용. 소수 보유 종목엔 맞지 않음 |
| 52주 고가 근접 (George·Hwang 2004) | 현재가 ÷ 52주 고가가 높을수록 매수 | 월 약 0.45%, 장기 반전 없음 | 2차 | 후속 연구(Huddart 등 2009)와 상충, 심리 비관기 음(−) 수익 |
| 돌파 (터틀 트레이딩) | 20일(또는 55일) 고가 돌파 진입, 10일(또는 20일) 저가 이탈 청산, 손절 2N(N = 20일 ATR) | 공개된 실전 규칙 | 2차(원본 규칙서 미확인) | 건너뛰기 규칙·추가 매수 간격은 출처마다 다름 |

## 3. 보조지표(오실레이터) 관례값

| 지표 | 관례 설정 | 흔한 신호 | 검증 |
|---|---|---|---|
| RSI (Wilder 1978) | 14일, 30/70 | TradingView: RSI < 30이고 상승 중이면 매수, > 70이고 하락 중이면 매도 | 원문(TradingView) |
| MACD (Appel) | 12·26 EMA, 시그널 9 | 시그널선 교차 | 2차 |
| 볼린저 밴드 | 20일 SMA ± 2σ | 밴드 이탈 | 2차 |
| 스토캐스틱 | 14·3·3 | %K·%D < 20이고 %K > %D면 매수, > 80이고 %K < %D면 매도 | 원문(TradingView) |

이 값들은 **관례**이며 최적값으로 검증된 수치가 아니다.

## 4. 여러 지표 묶는 방식 — TradingView Technical Ratings (원문)

- 이동평균 15개(SMA·EMA 10·20·30·50·100·200, Hull 9, VWMA 20, 일목균형표): 가격 > 이동평균이면 +1, < 이면 −1.
- 오실레이터(RSI·스토캐스틱·CCI·ADX 등)도 각각 +1/0/−1.
- 점수 = 평균(−1~+1). 강한 매도 < −0.5, 매도 −0.5~−0.1, 중립 −0.1~0.1, 매수 0.1~0.5, 강한 매수 > 0.5.
- 기준값을 어떻게 정했는지·검증했는지는 공개하지 않는다. TradingView도 이것만으로 매매하지 말라고 안내한다.

## 5. 가치 평가 기준

| 방식 | 기준 수치 | 검증 | 주의 |
|---|---|---|---|
| Morningstar 별점 | 적정가(DCF) 대비 할인율. 5성 필요 할인: 불확실성 낮음 20%, 보통 30%, 높음 40%, 매우 높음 50%, 극단 75%. 1성 프리미엄: 25%, 35%, 55%, 75%, 300% | 2차(방법론 FAQ 요약) | 적정가 추정 자체가 분석가 판단 |
| 그레이엄 수 | 적정 상한가 = √(22.5 × EPS × 주당순자산). 22.5 = PER 15 × PBR 1.5 | 2차 | 적자·자산 적은 고성장 기업엔 부적합 |
| 피오트로스키 F-스코어 (2000) | 재무 신호 9개 각 0/1. 8–9점 매수, 0–2점 회피 | 2차 | 원 논문 1976–1996 성과(약 23%/년)는 해석이 엇갈리고, 이후 미국 가치주에선 약화·소멸 보고 |
| 애널리스트 합의 (Barber 외 2001) | 합의 의견 상위 매수·하위 매도 | 2차 | 연 4%+ 초과수익(비용 전)이나 개인 투자자는 거래비용에 상쇄 |
| Zacks Rank | 이익 추정치 상향·하향(동의·크기·상승여지·서프라이즈) 기준 5등급, 상위 5% = Strong Buy | 2차(회사 자체 주장) | 성과 수치는 독립 검증 없음 |

## 6. 매도·위험 관리 기준

| 규칙 | 기준 | 근거 | 검증 |
|---|---|---|---|
| 손절 (Kaminski·Lo 2014) | 가격이 무작위 보행이면 손절은 기대수익을 늘리지 못함. 모멘텀(추세 지속)이 있을 때만 도움 | 미국 주식 월간 1950–2004: 손절 후 기간에 월 0.5–1.0%p 개선(논문 초기판) | 2차 |
| 리밸런싱 (Vanguard 2010) | 연 1회 또는 반기 점검, 목표 비중에서 5%p 벗어나면 조정 | 빈도별 위험조정 수익 차이 작고 비용은 빈도에 비례 | 2차 |
| 리밸런싱 (Vanguard 2024, 타깃데이트펀드) | 2%p(200bp) 임계값 | 거래비용 절감으로 달력 방식보다 유리 | 2차 |

## 7. 공통 교훈

- 기술적 분석 연구 95편 중 56편 긍정, 20편 부정, 19편 혼재. 이익은 주로 1990년대 초까지이고 데이터 스누핑·거래비용 추정 문제가 남는다(Park·Irwin 2007, 2차).
- 근거가 상대적으로 강한 축: **월 단위 추세(이동평균·12개월 모멘텀)**, **안전마진을 둔 가치 평가**, **정해진 규칙의 리밸런싱**.
- 근거가 약한 축: 오실레이터 기준값(30/70 등)은 관례일 뿐이다. 여러 지표를 섞어 점수화하는 방식도 기준값이 임의적이다.
- 규칙을 많이 시험할수록 과거에만 맞는 규칙을 고르기 쉽다. 기준은 먼저 정하고 나중에 확인해야 한다.

## 출처

- Brock, Lakonishok, LeBaron (1992), Journal of Finance 47(5): https://ideas.repec.org/a/bla/jfinan/v47y1992i5p1731-64.html
- Faber 리뷰(Juniata Voices): https://admissions.juniata.edu/offices/juniata-voices/media/andrew-and-castro.pdf
- Moskowitz, Ooi, Pedersen / Jegadeesh, Titman: https://www.nber.org/system/files/working_papers/w7159/w7159.pdf, https://my.morningstar.com/my/news/136385/absolute-and-relative-momentum-a-primer-(part-1).aspx
- George, Hwang (2004): https://www.bauer.uh.edu/tgeorge/papers/gh5-paper.pdf
- 터틀 규칙(2차): https://trendspider.com/learning-center/richard-dennis-turtle-trading-strategy/
- TradingView Technical Ratings: https://tradingview.com/support/solutions/43000614331-technical-ratings
- Morningstar 불확실성 등급: https://www.morningstar.com/investing-terms/fair-value-uncertainty, https://advisor.morningstar.com/Enterprise/VTC/URFAQ.pdf
- 그레이엄 수: https://en.wikipedia.org/wiki/Graham_number
- 피오트로스키 재현: https://researchworks.creighton.edu/esploro/outputs/journalArticle/Value-Stocks-and-Accounting-Screens-Has/991006117468602656
- Barber 외 (2001): https://www.gsb.stanford.edu/faculty-research/working-papers/can-investors-profit-prophets-consensus-analyst-recommendations
- Zacks Rank: https://www.zacks.com/upload_education/zrank.pdf
- Kaminski, Lo (2014): https://dspace.mit.edu/handle/1721.1/114876
- Sullivan, Timmermann, White (1999): https://econpapers.repec.org/RePEc:bla:jfinan:v:54:y:1999:i:5:p:1647-1691
- Park, Irwin (2007): https://econpapers.repec.org/RePEc:bla:jecsur:v:21:y:2007:i:4:p:786-826
- Vanguard 리밸런싱: https://www.aaii.com/files/journal/pdf/best-practices-for-portfolio-rebalancing.pdf, https://corporate.vanguard.com/content/dam/corp/research/pdf/the_rebalancing_edge_optimizing_target_date_fund_rebalancing_through_threshold_based_strategies.pdf
