import type { Status } from "../api/types";
import { type ThemeChoice, useTheme } from "../lib/theme";

export type PageId = "dashboard" | "balance" | "market" | "analysis" | "backtest" | "chat";

export const PAGES: { id: PageId; label: string; icon: string }[] = [
  { id: "dashboard", label: "자산 대시보드", icon: "◧" },
  { id: "balance", label: "잔고 · CSV 가져오기", icon: "⇪" },
  { id: "market", label: "가격 · 뉴스", icon: "◷" },
  { id: "analysis", label: "종목 분석", icon: "⌁" },
  { id: "backtest", label: "점수 백테스트", icon: "≋" },
  { id: "chat", label: "채팅", icon: "✦" },
];

const THEMES: { id: ThemeChoice; label: string }[] = [
  { id: "auto", label: "자동" },
  { id: "light", label: "밝게" },
  { id: "dark", label: "어둡게" },
];

export default function Sidebar({ current, status }: { current: PageId; status?: Status }) {
  const [theme, setTheme] = useTheme();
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
        <div className="status-dot" style={status ? undefined : { background: "var(--muted)" }} /> 127.0.0.1 · {status ? (status.demo ? "데모 모드" : "로컬 데이터") : "연결 확인 중"}
        <div className="muted small">USD · 미국 주식/ETF</div>
        <div className="theme-switch" role="radiogroup" aria-label="화면 테마">
          {THEMES.map((t) => (
            <button key={t.id} role="radio" aria-checked={theme === t.id} className={theme === t.id ? "active" : ""} onClick={() => setTheme(t.id)}>
              {t.label}
            </button>
          ))}
        </div>
      </div>
    </aside>
  );
}
