import { useEffect, useState } from "react";
import { api } from "./api/client";
import { useApi } from "./api/useApi";
import Sidebar, { type PageId, PAGES } from "./components/Sidebar";
import Analysis from "./pages/Analysis";
import Balance from "./pages/Balance";
import Chat from "./pages/Chat";
import DailyReport from "./pages/DailyReport";
import Dashboard from "./pages/Dashboard";
import Market from "./pages/Market";

const readHash = (): PageId => {
  const id = window.location.hash.replace("#/", "") as PageId;
  return PAGES.some((p) => p.id === id) ? id : "dashboard";
};

export default function App() {
  const [page, setPage] = useState<PageId>(readHash);
  const status = useApi(api.status);

  useEffect(() => {
    const onHash = () => setPage(readHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  return (
    <div className="app">
      <Sidebar current={page} status={status.data} />
      <main className="main">
        {status.data?.demo && (
          <div className="demo-banner">
            데모 모드 · 화면의 잔고·가격·뉴스는 임시 폴더의 합성 데이터이며 실제 자산과 무관합니다. 종료하면 삭제됩니다.
          </div>
        )}
        {status.error && <div className="notice notice-bad">{status.error.message}</div>}
        {page === "dashboard" && <Dashboard />}
        {page === "report" && <DailyReport status={status.data} />}
        {page === "balance" && <Balance />}
        {page === "market" && <Market status={status.data} />}
        {page === "analysis" && <Analysis status={status.data} />}
        {page === "chat" && <Chat />}
      </main>
    </div>
  );
}
