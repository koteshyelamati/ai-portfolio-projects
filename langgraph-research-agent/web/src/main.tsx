import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { createClient } from "./api/client";
import "./styles.css";

// Same origin by default: the Vite dev proxy or FastAPI serving the build (RESEARCH_WEB_DIR).
const api = createClient(import.meta.env.VITE_API_URL ?? "");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App api={api} />
  </StrictMode>,
);
