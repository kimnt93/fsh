import {
  borderWidth,
  breakpoint,
  duration,
  fontFamily,
  fontSize,
  fontWeight,
  layout,
  lineHeight,
  radius,
  space,
  target,
  themes,
  type ColorTheme,
} from "./tokens";

// tokens.ts as CSS custom properties: --space-3, --font-size-md, --color-text-muted, ...
// The app shell puts this text in a <style> element once; the CSS of the primitives reads it.

type Values = Readonly<Record<string | number, string | number>>;

function kebab(name: string | number): string {
  return String(name).replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);
}

function declarations(prefix: string, values: Values, unit = ""): string[] {
  return Object.entries(values).map(([name, value]) => {
    const text = typeof value === "number" && unit ? `${value}${unit}` : String(value);
    return `  --${prefix}-${kebab(name)}: ${text};`;
  });
}

function colors(theme: ColorTheme): string[] {
  return Object.entries(theme).flatMap(([group, values]) => declarations(`color-${group}`, values));
}

export function tokensCss(): string {
  const base = [
    ...declarations("space", space, "px"),
    ...declarations("radius", radius, "px"),
    ...declarations("border-width", borderWidth, "px"),
    ...declarations("font-size", fontSize, "px"),
    ...declarations("font-weight", fontWeight),
    ...declarations("line-height", lineHeight),
    ...declarations("font-family", fontFamily),
    ...declarations("duration", duration, "ms"),
    ...declarations("target", target, "px"),
    ...declarations("breakpoint", breakpoint, "px"),
    ...declarations("layout", layout, "px"),
  ];
  const [first, ...others] = Object.entries(themes);
  const blocks = [`:root {\n${[...base, ...(first ? colors(first[1]) : [])].join("\n")}\n}`];
  for (const [name, theme] of others) {
    blocks.push(`[data-theme="${name}"] {\n${colors(theme).join("\n")}\n}`);
  }
  return `${blocks.join("\n")}\n`;
}
