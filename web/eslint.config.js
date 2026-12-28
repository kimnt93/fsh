import js from "@eslint/js";
import jsxA11y from "eslint-plugin-jsx-a11y-x";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

// jsx-a11y-x is the ESLint 10 fork of eslint-plugin-jsx-a11y: the same rules, prefixed jsx-a11y-x/.
// The handoff check fails on any of its errors and on a core rule that is not an error.
export default tseslint.config(
  { ignores: ["dist", ".gallery", "playwright-report", "test-results", "shots", ".design", "tools"] },
  js.configs.recommended,
  ...tseslint.configs.strict,
  reactHooks.configs.flat.recommended,
  { files: ["{src,live}/**/*.tsx"], ...jsxA11y.configs.strict },
  {
    files: ["{src,live}/**/*.tsx"],
    rules: { "jsx-a11y-x/control-has-associated-label": "error" },
  },
  {
    files: ["{src,live}/**/*.{ts,tsx}"],
    rules: {
      // The words of strangers are text, never HTML.
      "no-restricted-syntax": [
        "error",
        ...["dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML", "srcDoc", "srcdoc"].flatMap((name) =>
          [`Identifier[name="${name}"]`, `JSXIdentifier[name="${name}"]`, `Literal[value="${name}"]`].map((selector) => ({ selector, message: `${name} turns text into HTML` })),
        ),
      ],
    },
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
