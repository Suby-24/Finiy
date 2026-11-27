import { useEffect, useState } from "react";
import Sidebar, { type PageId, PAGES } from "./components/Sidebar";
import Dashboard from "./pages/Dashboard";
import Balance from "./pages/Balance";
import Market from "./pages/Market";
import Chat from "./pages/Chat";

const readHash = (): PageId => {
  const id = window.location.hash.replace("#/", "") as PageId;
  return PAGES.some((p) => p.id === id) ? id : "dashboard";
};

export default function App() {
  const [page, setPage] = useState<PageId>(readHash);

  useEffect(() => {
    const onHash = () => setPage(readHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  return (
    <div className="app">
      <Sidebar current={page} />
      <main className="main">
        <div className="draft-banner">
          디자인 시안 · 화면의 모든 숫자와 기사는 합성 예시 데이터이며 기능은 아직 연결되지 않았습니다.
        </div>
        {page === "dashboard" && <Dashboard />}
        {page === "balance" && <Balance />}
        {page === "market" && <Market />}
        {page === "chat" && <Chat />}
      </main>
    </div>
  );
}
