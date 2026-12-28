import { tokensCss } from "./css";
import { themes, type ColorTheme } from "./tokens";

// Contrast is a property of the tokens, so it is tested here once instead of on every screen.

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((at) => Number.parseInt(hex.slice(at, at + 2), 16) / 255);
  const [r = 0, g = 0, b = 0] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return ((light ?? 0) + 0.05) / ((dark ?? 0) + 0.05);
}

function pairs(t: ColorTheme): [string, string, string, number][] {
  const surfaces: [string, string][] = [
    ["canvas", t.bg.canvas],
    ["surface", t.bg.surface],
    ["sunken", t.bg.sunken],
  ];
  const everywhere = surfaces.flatMap(([name, bg]): [string, string, string, number][] => [
    [`text on ${name}`, t.text.default, bg, 4.5],
    [`muted text on ${name}`, t.text.muted, bg, 4.5],
    [`focus ring on ${name}`, t.border.focus, bg, 3],
    [`control border on ${name}`, t.border.strong, bg, 3],
    [`the for bar on ${name}`, t.evidence.for, bg, 3],
    [`the against bar on ${name}`, t.evidence.against, bg, 3],
    [`for text on ${name}`, t.evidence.forText, bg, 4.5],
    [`against text on ${name}`, t.evidence.againstText, bg, 4.5],
    [`danger text on ${name}`, t.status.danger, bg, 4.5],
  ]);
  return [
    ...everywhere,
    ["text on an ink button", t.text.onAction, t.action.primary, 4.5],
    ["text on a pressed ink button", t.text.onAction, t.action.primaryActive, 4.5],
    ["text on the marker", t.text.onMark, t.mark.bg, 4.5],
    ["for text on its tint", t.evidence.forText, t.evidence.forBg, 4.5],
    ["against text on its tint", t.evidence.againstText, t.evidence.againstBg, 4.5],
    ["danger text on its tint", t.status.danger, t.status.dangerBg, 4.5],
  ];
}

describe.each(Object.entries(themes))("the %s theme", (_name, theme) => {
  it.each(pairs(theme))("%s reaches the WCAG AA contrast", (_label, foreground, background, minimum) => {
    expect(contrast(foreground, background)).toBeGreaterThanOrEqual(minimum);
  });
});

it("every var() in the CSS names a token", () => {
  const defined = new Set([...tokensCss().matchAll(/--([a-z0-9-]+):/g)].map((match) => match[1]));
  const sheets = import.meta.glob<string>("../**/*.css", { query: "?raw", import: "default", eager: true });
  const missing = Object.entries(sheets).flatMap(([file, text]) =>
    [...text.matchAll(/var\(--([a-z0-9-]+)/g)]
      .map((match) => match[1])
      .filter((name) => name !== undefined && !defined.has(name))
      .map((name) => `${file}: --${name}`),
  );
  expect(missing).toEqual([]);
});
