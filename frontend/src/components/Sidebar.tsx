export type PageId = "dashboard" | "balance" | "market" | "chat";

export const PAGES: { id: PageId; label: string; icon: string }[] = [
  { id: "dashboard", label: "자산 대시보드", icon: "◧" },
  { id: "balance", label: "잔고 · CSV 가져오기", icon: "⇪" },
  { id: "market", label: "가격 · 뉴스", icon: "◷" },
  { id: "chat", label: "채팅", icon: "✦" },
];

export default function Sidebar({ current }: { current: PageId }) {
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark">F</span>
        <div>
          <div className="brand-name">Finiy</div>
          <div className="brand-sub">로컬 금융 비서</div>
        </div>
      </div>
      <nav>
        {PAGES.map((p) => (
          <a key={p.id} href={`#/${p.id}`} className={`nav-item${current === p.id ? " active" : ""}`}>
            <span className="nav-icon" aria-hidden>
              {p.icon}
            </span>
            {p.label}
          </a>
        ))}
      </nav>
      <div className="sidebar-foot">
        <div className="status-dot" /> 127.0.0.1 · 로컬 실행
        <div className="muted small">USD · 미국 주식/ETF</div>
      </div>
    </aside>
  );
}
