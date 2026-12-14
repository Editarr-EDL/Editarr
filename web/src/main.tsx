import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { AuthenticationGate } from "./auth/auth-gate";
import { AdministratorLogin } from "./auth/auth-login";
import { initializeRuntimeUrls } from "./shared/runtime-urls";
import "./styles.css";

const JellyfinSetup = lazy(() => import("./auth/auth-setup").then((module) => ({ default: module.JellyfinSetup })));

const root = document.getElementById("root")!;

try {
  initializeRuntimeUrls();
  createRoot(root).render(
    <StrictMode>
      <AuthenticationGate setupRequired={<Suspense fallback={<p className="loading-state">Loading…</p>}><JellyfinSetup /></Suspense>} unauthenticated={<AdministratorLogin />}><App /></AuthenticationGate>
    </StrictMode>
  );
} catch (error) {
  root.setAttribute("role", "alert");
  root.textContent = error instanceof Error ? error.message : "Editarr runtime bootstrap is invalid.";
}
