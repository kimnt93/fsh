import js from "@eslint/js";
import jsxA11y from "eslint-plugin-jsx-a11y-x";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

// jsx-a11y-x is the ESLint 10 fork of eslint-plugin-jsx-a11y: the same rules, prefixed jsx-a11y-x/.
// The handoff check fails on any of its errors and on a core rule that is not an error.
export default tseslint.config(
  { ignores: ["dist", "playwright-report", "test-results", "shots", ".design", "tools"] },
  js.configs.recommended,
  ...tseslint.configs.strict,
  reactHooks.configs.flat.recommended,
  { files: ["src/**/*.tsx"], ...jsxA11y.configs.strict },
  {
    files: ["src/**/*.tsx"],
    rules: { "jsx-a11y-x/control-has-associated-label": "error" },
  },
  {
    rules: {
      "no-console": "error",
      "@typescript-eslint/no-explicit-any": "error",
      // { why, ...rest } is how a field is left out.
      "@typescript-eslint/no-unused-vars": ["error", { ignoreRestSiblings: true }],
      "@typescript-eslint/ban-ts-comment": ["error", { "ts-expect-error": "allow-with-description" }],
    },
  },
);
