# 장기 일봉 백테스트 (Stooq 대량 파일)

상태: 2026-12-13 사용자 선택으로 구현. 명령줄 전용.

## 1. 사용자 선택

- 데이터: Stooq 미국 일봉 ASCII 묶음(`d_us_txt.zip`). 사용자가 직접 받아 `data/private/stooq/`에 둔다. 개인용 전용 데이터라 커밋·업로드하지 않는다.
- 저장: 백테스트 전용 DB `data/private/history.sqlite3`. 시세 캐시·화면과 섞지 않는다.
- 종목: 유동성 거르기 + 무작위 표본.
- 연결: 명령줄만(화면 없음).
- 기간: 시작일 지정, 기본 2000-01-01.

## 2. 규칙

- 압축 파일은 풀지 않고 안의 파일을 바로 읽는다. 헤더가 Stooq 형식과 다르면 멈춘다.
- 값이 0 이하이거나 고가·저가가 시가·종가를 감싸지 않는 행은 버리고 개수를 센다.
- 유동성: 그날까지 60거래일 평균 거래대금(종가 × 거래량) $20M 이상, 종가 $5 이상.
- 종목 목록: 시작일 이후 한 번이라도 유동성을 만족한 주식·ETF. SPY는 기준 지수라 제외.
- 무작위 표본: 목록을 정렬한 뒤 `random.Random(seed)`로 `count`개(기본 300, 시드 0).
- 표본 주(週): 시작일 이후이면서 **그 날짜에** 유동성을 만족한 주만 쓴다. 미래 정보를 쓰지 않는다.
- 점수·수익률·구간 계산은 기존 6e 백테스트·분할 검증과 같다. 검증의 확인 결과는 `confirm` 전까지 숨긴다(실행당 1회).
- 일봉은 시작일 2년 전부터 저장한다(252봉 점수와 12개월 수익률 준비 기간).

## 3. 명령

`backend/`에서 실행한다.

```bash
../.venv/bin/python -m app.history_cli scan ../data/private/stooq/d_us_txt.zip --start 2000-01-01
```

```bash
../.venv/bin/python -m app.history_cli backtest --count 300 --seed 0 --weights 25/25/25/10/15
```

```bash
../.venv/bin/python -m app.history_cli validate --count 300 --seed 0
```

```bash
../.venv/bin/python -m app.history_cli confirm 1 0
```

`backtest` 결과는 `data/private/history_reports/`에 JSON으로 남는다. 검증 실행은 `history.sqlite3` 안에 저장한다(화면의 검증 이력과 별개).

## 3a. 화면 보기 (2026-12-13 사용자 승인)

- 화면 "검증 결과"(`#/backtest`)는 보기만 한다. 실행·확정·삭제 버튼 없음.
- `GET /api/history/reports`: `data/private/history_reports/` 안 이름이 `backtest-YYYYMMDDTHHMMSSZ-seedS-nN.json`인 파일만 읽어 최신순으로 돌려준다(경로는 응답에 없음). 읽을 수 없는 파일은 `skipped`로 센다.
- `GET /api/history/validations`: `history.sqlite3`의 검증 실행. 확인용 결과는 `history_cli confirm` 뒤에만 보인다.
- 표는 "70 이상 − 50 미만 차이 [95% 구간] 판정"만 보여 준다(사용자 승인). 구간별 평균·중앙값 등 자세한 수치는 명령줄 출력과 결과 파일에서 본다.
- 데모 모드는 빈 목록. 이전 화면 실행(일봉 2년) 기록은 접힌 카드에서 보기·지우기만 한다.

## 4. 한계

- 생존 편향: 묶음에 지금 상장된 종목만 있는 것으로 보인다. 망한 종목이 빠져 "싸게 사기" 규칙의 성과가 실제보다 좋게 나올 수 있다. 결과는 상한으로 읽는다.
- 수정주가: Stooq 공식 설명이 없다. 분할·배당 반영으로 보이는 소수 거래량이 있다.
- 기준 지수: 묶음의 SPY 일봉은 2005-02-25부터다. B1(SPY 대비 12개월)을 계산할 수 없는 2006년 초 이전 주는 표본에서 빠진다.
- 이 데이터로 고른 가중치도 표본 안 결과다. 진짜 확인은 전진 기록이다.
