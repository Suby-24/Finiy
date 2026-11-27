import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge, Card, Notice, PageHeader, Stat } from "../components/ui";
import { formatPct, formatSignedPct, formatSignedUsd, formatUsd, pnlTone } from "../lib/format";
import { balance, summarize, weightLimits } from "../mock/data";

// Neutral categorical palette: avoids pure red/blue so it never reads as gain/loss.
const COLORS = ["#4f46e5", "#14a39a", "#e0a020", "#a855f7", "#64748b", "#0ea5e9"];
const CASH_COLOR = "var(--cash)";

export default function Dashboard() {
  const s = summarize();
  const limit = weightLimits.default;
  const composition = [
    ...s.rows.map((r) => ({ name: r.ticker, value: r.weight })),
    { name: "현금", value: s.cashWeight },
  ];
  const mixedDates = s.dates.length > 1;

  return (
    <>
      <PageHeader
        title="자산 대시보드"
        subtitle={`잔고 기준일 ${balance.balanceDate} · 가격은 저장된 캐시 기준`}
        actions={<button className="btn" disabled title="기능 미연결">평가 새로고침</button>}
      />

      <div className="stat-grid">
        <Stat label="총자산" value={formatUsd(s.total)} hint={`종목 ${formatUsd(s.securities)} + 현금 ${formatUsd(balance.cash)}`} />
        <Stat
          label="미실현 평가손익 · 손익률"
          value={formatSignedUsd(s.pnl)}
          tone={pnlTone(s.pnl)}
          aside={<Badge tone={pnlTone(s.pnl) ?? "neutral"}>{formatSignedPct(s.pnlRate)}</Badge>}
          hint={`매입원가 ${formatUsd(s.cost)} 대비 · 현금 제외`}
        />
        <Stat label="현금 비중" value={formatPct(s.cashWeight)} hint="총자산 기준" />
        <Stat label="최대 종목 비중" value={formatPct(s.largest.weight)} hint={`${s.largest.ticker} · 총자산 기준`} />
        <Stat
          label="비중 상한 초과"
          value={limit === null ? "미설정" : `${s.exceeded.length}개`}
          tone={s.exceeded.length > 0 ? "warn" : undefined}
          hint={limit === null ? "사용자가 상한을 정하지 않았습니다" : s.exceeded.length > 0 ? s.exceeded.map((r) => r.ticker).join(", ") : "모든 종목이 상한 이내"}
        />
        <Stat
          label="가격 기준일"
          value={mixedDates ? `${s.dates[0]} ~ ${s.dates[s.dates.length - 1]}` : s.dates[0]}
          hint={mixedDates ? <Badge tone="warn">기준일 혼재</Badge> : <Badge tone="good">동일 기준일</Badge>}
        />
      </div>

      {mixedDates && (
        <Notice tone="warn">
          종목별 가격 기준일이 서로 다릅니다. 같은 시점의 스냅샷이 아니므로 종목별 기준일을 함께 확인하세요.
        </Notice>
      )}

      <div className="grid-3">
        <Card title="자산 구성" extra={<span className="muted small">총자산 대비 비중</span>}>
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={240}>
              <PieChart>
                <Pie data={composition} dataKey="value" nameKey="name" innerRadius={62} outerRadius={100} paddingAngle={1.5}>
                  {composition.map((c, i) => (
                    <Cell key={c.name} fill={c.name === "현금" ? CASH_COLOR : COLORS[i % COLORS.length]} />
                  ))}
                </Pie>
                <Tooltip formatter={(v: number) => formatPct(v)} />
              </PieChart>
            </ResponsiveContainer>
            <ul className="legend">
              {composition.map((c, i) => (
                <li key={c.name}>
                  <span className="swatch" style={{ background: c.name === "현금" ? CASH_COLOR : COLORS[i % COLORS.length] }} />
                  {c.name}
                  <span className="legend-value">{formatPct(c.value)}</span>
                </li>
              ))}
            </ul>
          </div>
        </Card>

        <Card
          title="종목별 비중과 상한"
          extra={limit !== null ? <Badge tone="info">기본 상한 {limit}%</Badge> : <Badge>상한 미설정</Badge>}
        >
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={s.rows} margin={{ top: 10, right: 16, left: -10, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--border)" />
              <XAxis dataKey="ticker" tickLine={false} axisLine={false} />
              <YAxis unit="%" tickLine={false} axisLine={false} domain={[0, 40]} />
              <Tooltip formatter={(v: number) => formatPct(v)} />
              {limit !== null && <ReferenceLine y={limit} stroke="var(--warn)" strokeDasharray="6 4" label={{ value: "상한", position: "right", fill: "var(--warn)", fontSize: 12 }} />}
              <Bar dataKey="weight" radius={[6, 6, 0, 0]}>
                {s.rows.map((r) => (
                  <Cell key={r.ticker} fill={limit !== null && r.weight > limit ? "var(--warn)" : "var(--accent)"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </Card>
        <Card title="집중도 진단">
          <dl className="kv">
            <dt>최대 종목</dt>
            <dd>
              {s.largest.ticker} {formatPct(s.largest.weight)}
            </dd>
            <dt>상위 3개 합계</dt>
            <dd>{formatPct(s.top3)}</dd>
            <dt>HHI (종목만)</dt>
            <dd>{s.hhi.toFixed(0)}</dd>
            <dt>유효 종목 수</dt>
            <dd>{s.effective.toFixed(2)}</dd>
          </dl>
          <p className="muted small">
            비중은 현금 포함 총자산 기준입니다. HHI는 종목 평가액만으로 계산합니다(0–10,000). 상한은 사용자가 정한 경우에만 점검합니다.
          </p>
        </Card>
      </div>

        <Card title="보유 종목">
          <table className="table">
            <thead>
              <tr>
                <th>종목</th>
                <th className="num">수량</th>
                <th className="num">평균 매수가</th>
                <th className="num">가격</th>
                <th>가격 기준일 · 출처</th>
                <th className="num">매입원가</th>
                <th className="num">평가액</th>
                <th className="num">평가손익</th>
                <th className="num">손익률</th>
                <th className="num">비중</th>
              </tr>
            </thead>
            <tbody>
              {s.rows.map((r) => (
                <tr key={r.ticker}>
                  <td className="ticker">{r.ticker}</td>
                  <td className="num">{r.quantity}</td>
                  <td className="num">{formatUsd(r.averageCost)}</td>
                  <td className="num">{formatUsd(r.price)}</td>
                  <td>
                    {r.priceDate} <Badge tone={r.source === "manual" ? "warn" : "neutral"}>{r.source === "manual" ? "수동" : "Massive"}</Badge>
                  </td>
                  <td className="num">{formatUsd(r.costBasis)}</td>
                  <td className="num">{formatUsd(r.marketValue)}</td>
                  <td className={`num tone-${pnlTone(r.pnl) ?? "neutral"}`}>{formatSignedUsd(r.pnl)}</td>
                  <td className={`num tone-${pnlTone(r.pnl) ?? "neutral"}`}>{formatSignedPct(r.pnlRate)}</td>
                  <td className="num">
                    {formatPct(r.weight)} {limit !== null && r.weight > limit && <Badge tone="warn">상한 초과</Badge>}
                  </td>
                </tr>
              ))}
              <tr className="row-muted">
                <td>현금 (USD)</td>
                <td colSpan={5} />
                <td className="num">{formatUsd(balance.cash)}</td>
                <td colSpan={2} />
                <td className="num">{formatPct(s.cashWeight)}</td>
              </tr>
            </tbody>
          </table>
        </Card>
    </>
  );
}
