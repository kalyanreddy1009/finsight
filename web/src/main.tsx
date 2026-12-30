import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { App } from "./App";
import "./styles/fonts.css";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/ambient.css";
import "./styles/layout.css";
import "./styles/page-header.css";
import "./styles/controls.css";
import "./styles/switch.css";
import "./styles/content.css";
import "./styles/home.css";
import "./styles/motion.css";
import "./styles/charts.css";

const container = document.getElementById("root");
if (container === null) {
  throw new Error("Missing #root element in index.html");
}

createRoot(container).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
