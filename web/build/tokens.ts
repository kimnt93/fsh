import type { Plugin } from "vite";
import { tokensCss } from "../src/tokens/css";

const NAME = "virtual:tokens.css";

/** The tokens as a style sheet of their own: the policy of the dashboard allows no style in the page. */
export function tokens(): Plugin {
  return {
    name: "tokens",
    resolveId: (id) => (id === NAME ? `\0${NAME}` : null),
    load: (id) => (id === `\0${NAME}` ? tokensCss() : null),
  };
}
