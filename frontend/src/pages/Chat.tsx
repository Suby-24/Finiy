import { Badge, Card, PageHeader } from "../components/ui";

const steps = [
  { label: "요청 해석", meta: "0.4초" },
  { label: "도구 선택: 포트폴리오 평가", meta: "읽기 전용" },
  { label: "저장 잔고 + 캐시 가격 조회", meta: "로컬" },
  { label: "결과 설명 작성", meta: "1.2초" },
];

function RunDetails({ open = false }: { open?: boolean }) {
  return (
    <details className="run-details" open={open}>
      <summary>실행 과정 {steps.length}단계 · 도구 1회</summary>
      <ol className="steps">
        {steps.map((s) => (
          <li key={s.label} className="step step-done">
            <span className="step-dot" />
            {s.label}
            <span className="step-meta">{s.meta}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}

export default function Chat() {
  return (
    <>
      <PageHeader title="채팅" subtitle="자체 오케스트레이터가 도구를 실행하는 대화 화면 자리입니다." actions={<Badge tone="warn">오케스트레이터 미구현</Badge>} />
      <Card className="chat-card">
        <div className="messages">
          <div className="msg msg-user">[예시] 내 포트폴리오에서 비중이 너무 큰 종목 있어?</div>
          <div className="msg msg-bot">
            [예시 응답] 저장된 잔고와 캐시 가격으로 평가했습니다. VOO 비중이 29.21%로 설정한 상한 25%를 넘습니다. 가격 기준일이 종목마다 달라 같은 시점 비교가 아닙니다.
            <div className="msg-sources">근거: 포트폴리오 평가 도구 · 가격 기준일 2026-11-25 ~ 2026-11-26</div>
            <RunDetails open />
          </div>
          <div className="msg msg-user">[예시] NVDA를 10주로 바꿔서 저장해줘</div>
          <div className="msg msg-confirm">
            <strong>확인 필요</strong>
            <p>잔고 변경처럼 자산을 바꾸는 작업은 실행 전에 여기서 직접 승인합니다. [예시] NVDA 수량 8 → 10</p>
            <div className="confirm-row">
              <button className="btn" disabled>
                취소
              </button>
              <button className="btn btn-primary" disabled>
                승인
              </button>
            </div>
          </div>
        </div>
        <div className="composer">
          <input type="text" placeholder="오케스트레이터 연결 후 사용할 수 있습니다" disabled />
          <button className="btn btn-primary" disabled>
            보내기
          </button>
        </div>
      </Card>
    </>
  );
}
