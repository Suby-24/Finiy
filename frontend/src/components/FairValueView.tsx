import type { FairValue } from "../api/types";
import { formatUsd, n } from "../lib/format";
import { Conclusion } from "./Conclusion";
import { Notice, Stat } from "./ui";

const checkLabels = { operating: "영업이익", cash: "본업에서 남은 현금", interest: "이자 감당" };
const usd = (v: string | null) => (v === null ? "—" : formatUsd(n(v)));
const size = (v: string) => Math.abs(n(v)).toFixed(1) + "%";
const billions = (v: string) => (n(v) / 1e8).toLocaleString("ko-KR", { maximumFractionDigits: 0 }) + "억 달러";

function checkText({ key, passed, detail }: NonNullable<FairValue["checks"]>[number]) {
  const mark = passed === null ? "확인 불가" : passed ? "통과" : "미달";
  if (key === "interest") return detail === null ? "공시된 이자 자료 없음" : `${mark} · 영업이익이 이자의 ${detail}배 (기준 3배)`;
  return `${mark} · 확인된 연도 중 흑자 ${detail}년`;
}

const round = (v: string) => (n(v) >= 100 ? "$" + Math.round(n(v)).toLocaleString("en-US") : formatUsd(n(v)));

const verdicts = {
  earning_cash: "본업에서 돈을 벌고 있고 현금도 남습니다.",
  earning_no_cash: "본업은 흑자지만 투자까지 빼면 현금이 남지 않습니다.",
  earning: "본업에서 돈을 벌고 있습니다.",
  losing: "본업에서 돈을 벌지 못하고 있습니다.",
  cycle: "돈은 벌고 있지만 이익률이 평소의 2배가 넘어 가격은 계산하지 않습니다.",
};

/** Used when the price is not interpreted: what the annual filings alone say. */
function financeRows(data: FairValue): [string, string][] {
  const f = data.finances;
  if (!f) return [];
  const rows: [string, string][] = [];
  const years = ({ good, years }: { good: number; years: number }, yes: string, no: string) =>
    good === years ? `확인된 ${years}년 모두 ${yes}` : good === 0 ? `확인된 ${years}년 모두 ${no}` : `확인된 ${years}년 중 ${good}년 ${yes}`;
  const margin = data.margin && n(data.margin.now) > 0 && n(data.margin.average) > 0 ? data.margin : null;
  if (f.operating.years) rows.push(["본업 이익", years(f.operating, "흑자", "적자") + (margin ? ` · 이익률 ${margin.now}%, 5년 평균 ${margin.average}%` : "")]);
  if (f.cash.years) rows.push(["남은 현금", years(f.cash, "투자를 빼고도 남음", "투자를 빼면 부족")]);
  if (f.revenue_growth !== null) {
    const growth = n(f.revenue_growth);
    rows.push(["매출", growth === 0 ? "전년과 같습니다" : growth >= 1000 ? "전년보다 10배 넘게 늘었습니다" : `전년보다 ${size(f.revenue_growth)} ${growth > 0 ? "늘었습니다" : "줄었습니다"}`]);
  }
  if (data.checks?.some((c) => c.key === "interest" && c.passed === false)) rows.push(["이자 감당", "영업이익이 이자의 3배에 못 미칩니다"]);
  if (f.verdict && f.verdict !== "cycle" && data.reason) rows.push(["가격", data.reason]);
  return rows;
}

function headline(data: FairValue): string {
  if (data.finances?.verdict) return verdicts[data.finances.verdict];
  if (data.status === "held") return data.reason ?? "계산하지 않았습니다.";
  if (data.status === "current_only") return "재무가 불안해 주가를 해석하지 않습니다.";
  if (!data.price) return "비교할 주가가 없습니다.";
  if (!data.expectation) {
    return data.position?.place === "above"
      ? "5년 뒤 이익이 60배가 되어도 지금 주가가 설명되지 않습니다."
      : "이익이 거의 사라져도 설명되는 주가입니다. 빠진 변화가 없는지 확인하세요.";
  }
  const ratio = n(data.expectation.ratio);
  if (ratio >= 0.95 && ratio < 1.05) return "지금 주가는 5년 뒤 이익이 지금과 비슷해도 설명됩니다.";
  const times = ratio.toFixed(1) + "배";
  return ratio > 1
    ? `지금 주가가 맞으려면 5년 뒤 이익이 ${times}가 되어야 합니다.`
    : `지금 주가는 5년 뒤 이익이 ${times}로 줄어도 설명됩니다.`;
}

function health(data: FairValue): string | null {
  const { checks, state, margin } = data;
  if (!checks) return null;
  const failed = checks.filter((c) => !c.passed).map((c) => `${checkLabels[c.key]} ${c.passed === null ? "확인 불가" : "미달"}`);
  const parts = failed.length ? [failed.join(", ")] : [];
  if (state === "sound") {
    const unknownInterest = checks.some((c) => c.key === "interest" && c.detail === null);
    parts.push(`건실합니다. 돈을 벌고 있고 ${unknownInterest ? "공시된 이자 자료는 없습니다" : "이자도 감당합니다"}`);
  } else if (margin && n(margin.now) > n(margin.average) && state !== "weak") {
    parts.push(`이익률이 평소보다 높습니다 (지금 ${margin.now}%, 5년 평균 ${margin.average}%)`);
  }
  return parts.join(" · ") || null;
}

/** What the stored price needs, or why that cannot be said, in a sentence and three lines. */
export function FairValueConclusion({ data }: { data: FairValue }) {
  const { expectation: e, range, position } = data;
  const rows = financeRows(data);
  if (e) rows.push(["과거 기록", `${data.state === "peak" ? "이익률이 높았던" : "건실한"} 기업 ${e.total}건 중 ${e.reached}건이 ${n(e.ratio) >= 1.05 ? "그만큼 늘었습니다" : "그 이상이었습니다"}`]);
  const state = data.finances ? null : health(data);
  if (state) rows.push(["재무 상태", state]);
  if (range) {
    const place = position && { inside: ", 주가는 범위 안", below: `, 주가는 ${size(position.gap_pct ?? "0")} 아래`, above: n(position.gap_pct ?? "0") >= 100 ? ", 주가는 훨씬 위" : `, 주가는 ${size(position.gap_pct ?? "0")} 위` }[position.place];
    rows.push(["참고 가격", `${round(range.low)} ~ ${round(range.high)}${place ?? ""}`]);
  }
  const assumed = e ? `가정: 연 ${e.discount_pct}% 수익, 5년 이후 매년 ${e.growth_after_pct}% 성장. ` : "";
  const priced = data.price ? `주가 ${usd(data.price)} (${data.price_date}). ` : "";
  const filed = data.finances ? `${data.finances.end} 결산 기준. ` : "";
  return (
    <Conclusion headline={headline(data)} rows={rows} note={(filed || priced) + assumed + "참고용이며 매매 권고가 아닙니다."}>
      {data.warnings.map((w) => <Notice key={w} tone="warn">{w}</Notice>)}
    </Conclusion>
  );
}

function ReferencePrices({ data }: { data: FairValue }) {
  const { range, position, reach, market } = data;
  const place = position && {
    below: `주가는 범위보다 ${size(position.gap_pct ?? "0")} 아래`,
    inside: "주가는 범위 안",
    above: `주가는 범위보다 ${size(position.gap_pct ?? "0")} 위`,
  }[position.place];
  if (!range && !market) return null;
  return (
    <div className="grid-2">
      {range && (
        <Stat
          label="재무로 설명되는 가격 범위 (참고)"
          value={`${usd(range.low)} ~ ${usd(range.high)}`}
          hint={
            <>
              {place && <div>{place}</div>}
              {reach && <div>범위 하단까지 {size(reach.fall_pct)} 하락 필요 · 과거 차이가 비슷했던 {reach.total}건 중 {reach.reached}건이 나중에 도달</div>}
            </>
          }
        />
      )}
      {market && (
        <Stat
          label="시장 가격대 (차트, 1년)"
          value={`지지 ${usd(market.support)} · 저항 ${usd(market.resistance)}`}
          hint={`${market.as_of} 종가 기준 · 위 범위 계산에는 쓰지 않음`}
        />
      )}
    </div>
  );
}

/** Everything behind the conclusion; shown folded. */
export function FairValueDetails({ data }: { data: FairValue }) {
  const { basis, checks, sales, margin, investment, other } = data;
  return (
    <section aria-label="주가 해석의 근거">
      {basis && (
        <>
          <h4>돈을 벌고 있나</h4>
          <p className="muted small">{basis.end} 기준 {basis.quarters ? "최근 4개 분기" : "연간"} · 주당 금액</p>
          <div style={{ display: "grid", gap: 12, gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))" }}>
            <Stat label="순이익" value={usd(basis.eps)} />
            <Stat label="현금으로 뒷받침된 본업 이익" value={usd(basis.earnings)} hint={basis.cash_ratio !== null && `5년 이익 중 현금 비율 ${Math.round(n(basis.cash_ratio) * 100)}% 반영`} />
            <Stat label="투자까지 빼고 남은 현금" value={usd(basis.free_cash)} />
          </div>
        </>
      )}
      {checks && (
        <>
          <h4>건실한가</h4>
          {checks.map((c) => <div key={c.key}>{checkLabels[c.key]}: {checkText(c)}</div>)}
          {margin && <div>본업 이익률: 현재 {margin.now}% · 5년 평균 {margin.average}%</div>}
          {sales && <div className="muted small">참고 · 매출은 비교한 {sales.years}년 중 {sales.grew}년 증가</div>}
        </>
      )}
      {(data.range || data.market) && <h4>참고 가격</h4>}
      <ReferencePrices data={data} />
      {investment && (
        <div style={{ marginTop: 12 }}><Notice>
          큰 투자 진행 중: 닳은 설비를 채우고도 1년에 {billions(investment.extra)}를 더 투자합니다. 본전을 찾으려면 영업이익이 해마다 약 {billions(investment.needed_profit)}
          {investment.needed_pct && ` (현재의 ${investment.needed_pct}%)`} 더 필요합니다.
          {investment.capex_to_cash_pct && ` 설비투자는 영업현금흐름의 ${investment.capex_to_cash_pct}%입니다.`} 위 가격에는 반영하지 않았습니다.
        </Notice></div>
      )}
      {other && (
        <details>
          <summary>보조 값과 계산 방법</summary>
          <p>현재 이익이 그대로 유지될 때: {usd(other.current)}{other.weaker !== null && <> · 이익이 나빠질 때: {usd(other.weaker)}</>}</p>
          <p className="small muted">
            최근 본업 이익 중 현금으로 뒷받침된 부분에서 시작합니다. 비슷한 상태였던 기업의 5년 뒤 이익 변화(중간~상위 20%)를 적용하고, 성장에 필요한 투자를 뺀 뒤 연 9%로 할인합니다.
            이익률이 5년 평균의 1.3배 이상이면 이익률 고점으로 보고 5년 이후 성장을 더하지 않습니다.
          </p>
        </details>
      )}
      {data.status !== "held" && <p className="muted small">과거 {data.expectation?.firms ? `${data.expectation.firms}개 ` : ""}기업의 실제 이익 변화로 만든 참고값이며 확률이 아닙니다. 실제 결과는 범위를 자주 벗어났습니다.</p>}
    </section>
  );
}
