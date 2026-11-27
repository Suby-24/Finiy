import { Badge, Card, Notice, PageHeader } from "../components/ui";
import { formatUsd } from "../lib/format";
import { balance, positions } from "../mock/data";

const previewRows = [
  { ticker: "VOO", change: "unchanged", before: "5 @ $420.00", after: "5 @ $420.00" },
  { ticker: "AAPL", change: "changed", before: "10 @ $150.00", after: "12 @ $155.00" },
  { ticker: "MSFT", change: "unchanged", before: "4 @ $310.00", after: "4 @ $310.00" },
  { ticker: "QQQ", change: "added", before: "—", after: "3 @ $480.00" },
  { ticker: "NVDA", change: "removed", before: "8 @ $95.00", after: "—" },
];

const CHANGE_LABEL: Record<string, [string, "neutral" | "good" | "bad" | "warn" | "info"]> = {
  unchanged: ["변동 없음", "neutral"],
  changed: ["변경", "info"],
  added: ["추가", "good"],
  removed: ["제거", "bad"],
};

export default function Balance() {
  return (
    <>
      <PageHeader title="잔고 · CSV 가져오기" subtitle="현재 잔고 1개를 저장합니다. 가져오기는 미리보기 후 확인을 거쳐 전체 교체됩니다." />

      <div className="grid-2">
        <Card title="현재 저장된 잔고" extra={<span className="muted small">저장 시각 {balance.updatedAt.replace("T", " ").replace("Z", " UTC")}</span>}>
          <dl className="kv">
            <dt>잔고 기준일</dt>
            <dd>{balance.balanceDate}</dd>
            <dt>현금</dt>
            <dd>{formatUsd(balance.cash)}</dd>
            <dt>보유 종목</dt>
            <dd>{positions.length}개</dd>
          </dl>
          <table className="table compact">
            <thead>
              <tr>
                <th>종목</th>
                <th className="num">수량</th>
                <th className="num">평균 매수가</th>
              </tr>
            </thead>
            <tbody>
              {positions.map((p) => (
                <tr key={p.ticker}>
                  <td className="ticker">{p.ticker}</td>
                  <td className="num">{p.quantity}</td>
                  <td className="num">{formatUsd(p.averageCost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <Card title="1. CSV 선택과 입력">
          <div className="dropzone">
            <div className="dropzone-icon">⇪</div>
            <div>CSV 파일을 끌어다 놓거나 선택하세요</div>
            <div className="muted small">
              헤더 고정: <code>ticker,quantity,average_cost</code>
            </div>
          </div>
          <div className="form-row">
            <label>
              현금 (USD)
              <input type="text" placeholder="예: 1500.00" disabled />
            </label>
            <label>
              잔고 기준일
              <input type="date" disabled />
            </label>
          </div>
          <button className="btn btn-primary" disabled>
            미리보기
          </button>
        </Card>
      </div>

      <Card title="2. 미리보기" extra={<Badge tone="warn">아직 저장되지 않음</Badge>}>
        <Notice tone="bad">
          <strong>오류 예시</strong> · 4행 [quantity]: 숫자 형식이 아닙니다 · 6행 [ticker]: 2행과 중복된 티커입니다. 오류가 있으면 저장할 수 없습니다.
        </Notice>
        <table className="table">
          <thead>
            <tr>
              <th>종목</th>
              <th>변경</th>
              <th>현재 (수량 @ 평균 매수가)</th>
              <th>가져온 후</th>
            </tr>
          </thead>
          <tbody>
            {previewRows.map((r) => (
              <tr key={r.ticker} className={r.change === "removed" ? "row-removed" : ""}>
                <td className="ticker">{r.ticker}</td>
                <td>
                  <Badge tone={CHANGE_LABEL[r.change][1]}>{CHANGE_LABEL[r.change][0]}</Badge>
                </td>
                <td>{r.before}</td>
                <td>{r.after}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <Notice tone="warn">CSV에 없는 NVDA는 저장 시 제거됩니다. 현금 {formatUsd(1500)} → {formatUsd(1200)}</Notice>
      </Card>

      <Card title="3. 확인 후 저장">
        <p>저장하면 현재 잔고 전체가 교체되며, 저장 직전 상태가 자동으로 백업됩니다.</p>
        <div className="confirm-row">
          <label className="checkbox">
            <input type="checkbox" disabled /> 위 변경 내용을 확인했습니다
          </label>
          <button className="btn btn-danger" disabled>
            잔고 교체 저장
          </button>
        </div>
      </Card>
    </>
  );
}
