import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Modified by cloudsnacks (FORK_PATCHES.md): extensions register before the app renders.
import "@/extensions/installed";
import { getBranding, resolveAvailability } from "@/extensions/registry";
import App from "./App";
import "./i18n";
import "./index.css";

const branding = getBranding();
document.title = branding.name;
if (branding.favicon) {
  document.querySelector<HTMLLinkElement>('link[rel="icon"]')?.setAttribute("href", branding.favicon);
}

void resolveAvailability().then(() =>
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  ),
);
