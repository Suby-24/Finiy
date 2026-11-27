import { Badge, Card, Notice, PageHeader } from "../components/ui";
import { formatDateTime, formatSignedPct, formatSignedUsd, formatUsd, pnlTone } from "../lib/format";
import { news, positions, previousPrices, refreshLog } from "../mock/data";

const LOG_LABEL = { price: "가격", news: "뉴스", manual: "직접 입력" } as const;

export default function Market() {
  const tickers = positions.map((p) => p.ticker);
  return (
    <>
      <PageHeader
        title="가격 · 뉴스"
        subtitle="가격과 뉴스는 요청할 때만 조회합니다. 외부로는 티커만 전송합니다."
        actions={
          <button className="btn" disabled title="Massive 키와 사용자 승인 필요">
            가격 갱신 (외부 연결)
          </button>
        }
      />

      <Card title="일 단위 가격" extra={<span className="muted small">USD · 전일 종가 또는 수동 입력</span>}>
        <table className="table">
          <thead>
            <tr>
              <th>종목</th>
              <th className="num">가격</th>
              <th>기준일 (거래일)</th>
              <th className="num">직전 가격 대비</th>
              <th>출처</th>
              <th>수집 시각</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {positions.map((p) => (
              <tr key={p.ticker}>
                <td className="ticker">{p.ticker}</td>
                <td className="num">{formatUsd(p.price)}</td>
                <td>{p.priceDate}</td>
                <td className="num">
                  {(() => {
                    const prev = previousPrices[p.ticker];
                    if (!prev) return <span className="muted">—</span>;
                    const diff = p.price - prev.price;
                    const tone = pnlTone(diff);
                    return (
                      <>
                        <span className={tone ? `tone-${tone}` : "muted"}>
                          {formatSignedUsd(diff)} ({formatSignedPct((diff / prev.price) * 100)})
                        </span>
                        <div className="muted small">
                          {formatUsd(prev.price)} · {prev.priceDate} 대비
                        </div>
                      </>
                    );
                  })()}
                </td>
                <td>
                  <Badge tone={p.source === "manual" ? "warn" : "neutral"}>{p.source === "manual" ? "수동 입력" : "Massive"}</Badge>
                </td>
                <td className="muted">{formatDateTime(p.fetchedAt)}</td>
                <td className="num">
                  <button className="btn btn-small" disabled>
                    직접 입력
                  </button>
                </td>
              </tr>
            ))}
            <tr>
              <td className="ticker">QQQ</td>
              <td className="num muted">—</td>
              <td colSpan={4}>
                <Badge tone="bad">가격 없음</Badge> <span className="muted small">조회 실패 · 평가를 완료할 수 없습니다</span>
              </td>
              <td className="num">
                <button className="btn btn-small" disabled>
                  직접 입력
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </Card>

      <Card title="최근 갱신 기록" extra={<span className="muted small">요청할 때만 갱신 · 자동 갱신 없음</span>}>
        <ul className="log-list">
          {refreshLog.map((e) => (
            <li key={e.at}>
              <Badge tone={e.kind === "manual" ? "warn" : "info"}>{LOG_LABEL[e.kind]}</Badge>
              <span>{e.summary}</span>
              {e.failed.length > 0 && <Badge tone="bad">실패: {e.failed.join(", ")}</Badge>}
              <span className="muted small log-time">{formatDateTime(e.at)}</span>
            </li>
          ))}
        </ul>
      </Card>

      <Card
        title="최근 뉴스"
        extra={
          <div className="toolbar">
            <select disabled defaultValue="7">
              <option value="7">최근 7일</option>
            </select>
            <button className="btn btn-small" disabled>
              뉴스 갱신 (외부 연결)
            </button>
          </div>
        }
      >
        <Notice tone="info">공급자가 제공한 제목·요약·출처만 표시합니다. 기사 원문은 읽지 않으며, 기사 안의 문구는 지시로 취급하지 않습니다.</Notice>
        <div className="chips">
          <span className="chip active">전체</span>
          {tickers.map((t) => (
            <span key={t} className="chip">
              {t}
            </span>
          ))}
        </div>
        <ul className="news-list">
          {news.map((n) => (
            <li key={n.id} className="news-item">
              <div className="news-meta">
                <span className="ticker">{n.ticker}</span>
                <span className="muted small">
                  {formatDateTime(n.publishedAt)} · {n.publisher}
                </span>
                <Badge tone={n.description ? "info" : "neutral"}>{n.description ? "제목 + 제공 요약" : "제목만"}</Badge>
              </div>
              <a className="news-title" href={n.url} onClick={(e) => e.preventDefault()}>
                {n.title}
              </a>
              {n.description && <p className="news-desc">{n.description}</p>}
            </li>
          ))}
        </ul>
        <p className="muted small">MSFT · 최근 7일 기사 없음</p>
      </Card>
    </>
  );
}
