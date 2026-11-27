# 프런트엔드 (디자인 시안)

React 18 + TypeScript + Vite 8 + Recharts로 만든 로컬 화면의 **디자인 시안**입니다. 화면의 숫자·기사는 모두 `src/mock/data.ts`의 합성 예시이며 백엔드와 아직 연결되지 않았습니다. 버튼과 입력은 비활성 상태입니다.

## 사용자와 정한 사항 (2026-11-27)

- 범위: 디자인 시안 먼저, 기능 연결은 이후 단계
- 기술: React + TypeScript + Vite, 스타일은 일반 CSS + CSS 변수, 차트는 Recharts
- 레이아웃: 왼쪽 사이드바 + 밝은 테마
- 화면: 자산 대시보드, 잔고·CSV 가져오기, 가격·뉴스, 채팅(자리만)
- 표시: 한국어 화면, `$1,234.56`, 비중 `40.00%`(백엔드 값은 4자리 유지)
- Node.js 22 LTS(`frontend/.tool-versions`, asdf)와 npm 패키지 설치 승인

라우터 라이브러리는 감사 경고 때문에 쓰지 않았고 `#/dashboard` 같은 해시로 화면을 전환합니다. 화면용 표시 계산은 시안 전용이며, 실제 금융 계산은 Python 백엔드(Decimal)가 담당합니다.

## 실행

```sh
cd frontend
npm install        # package-lock.json 기준
npm run dev        # http://127.0.0.1:5173 (루프백 전용)
npm run build      # 타입 검사 + 빌드
```

## 구조

| 경로 | 내용 |
|---|---|
| `src/App.tsx` | 사이드바 레이아웃과 해시 기반 화면 전환 |
| `src/components/Sidebar.tsx`, `ui.tsx` | 메뉴, 카드·배지·통계·알림 공통 컴포넌트 |
| `src/pages/` | `Dashboard`, `Balance`, `Market`, `Chat` |
| `src/mock/data.ts` | 합성 예시 데이터 |
| `src/lib/format.ts` | 금액·비중·날짜 표시 형식 |
| `src/styles.css` | 색·간격 CSS 변수와 레이아웃 |
