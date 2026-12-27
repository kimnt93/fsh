import "@fontsource-variable/source-code-pro/index.css";
import "@fontsource-variable/source-sans-3/index.css";
import "@fontsource-variable/source-serif-4/index.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { tokensCss } from "../tokens/css";
import { App } from "./App";
import "./base.css";

const tokens = document.createElement("style");
tokens.textContent = tokensCss();
document.head.prepend(tokens);

const root = document.getElementById("root");
if (!root) {
  throw new Error("index.html has no #root element");
}
const draw = () =>
  createRoot(root).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
// The fonts come from this app. Drawn before them, the page would jump when they arrive.
const fonts = ["Source Sans 3 Variable", "Source Serif 4 Variable", "Source Code Pro Variable"];
void Promise.allSettled(fonts.map((name) => document.fonts.load(`1em "${name}"`))).then(draw);
