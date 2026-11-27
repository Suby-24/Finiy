import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
// Bundled locally from the pretendard npm package (OFL-1.1); no runtime font CDN.
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
