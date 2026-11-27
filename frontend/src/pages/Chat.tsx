import { Badge, Card, PageHeader } from "../components/ui";

const steps = [
  { label: "요청 해석", state: "done" },
  { label: "도구 선택: 포트폴리오 평가", state: "done" },
  { label: "저장 잔고 + 캐시 가격 조회", state: "done" },
  { label: "결과 설명 작성", state: "running" },
];

export default function Chat() {
  return (
    <>
      <PageHeader title="채팅" subtitle="자체 오케스트레이터가 도구를 실행하는 대화 화면 자리입니다." actions={<Badge tone="warn">오케스트레이터 미구현</Badge>} />
      <div className="chat-layout">
        <Card className="chat-card">
          <div className="messages">
            <div className="msg msg-user">[예시] 내 포트폴리오에서 비중이 너무 큰 종목 있어?</div>
            <div className="msg msg-bot">
              [예시 응답] 저장된 잔고와 캐시 가격으로 평가했습니다. VOO 비중이 29.21%로 설정한 상한 25%를 넘습니다. 가격 기준일이 종목마다 달라 같은 시점 비교가 아닙니다.
              <div className="msg-sources">근거: 포트폴리오 평가 도구 · 가격 기준일 2026-11-25 ~ 2026-11-26</div>
            </div>
            <div className="msg msg-confirm">
              <strong>확인 필요 예시</strong>
              <p>잔고 변경처럼 자산을 바꾸는 작업은 실행 전에 여기서 직접 승인합니다.</p>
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
        <Card title="실행 과정">
          <ol className="steps">
            {steps.map((s) => (
              <li key={s.label} className={`step step-${s.state}`}>
                <span className="step-dot" />
                {s.label}
              </li>
            ))}
          </ol>
          <p className="muted small">도구 호출·입력·결과와 시각이 실행 기록으로 남습니다.</p>
        </Card>
      </div>
    </>
  );
}
