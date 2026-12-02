import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { HttpChatClient } from "./api/client";
import { MockChatClient } from "./api/mock";
import "./styles/app.css";

// VITE_USE_MOCK=true runs the UI against an offline stand-in (no backend or API key needed).
const client = import.meta.env.VITE_USE_MOCK === "true" ? new MockChatClient() : new HttpChatClient();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App client={client} />
  </StrictMode>,
);
