// The design tokens: the only file where a raw color, size, font or time is written. Base scales
// first, then the theme: what each color is for. The web reads them as CSS custom properties (css.ts).
//
// The look in one rule: the interface is ink on paper, and color is evidence. Blue means "for the
// claim", orange means "against it", the yellow marker means "look here" (a match, or something that
// waits for the owner). Buttons, links and navigation are ink, so these three always mean the same.

export const space = { 0: 0, 1: 4, 2: 8, 3: 12, 4: 16, 5: 24, 6: 32, 7: 48 } as const;
export const radius = { sm: 2, md: 3, round: 999 } as const;
export const borderWidth = { thin: 1, thick: 2, focus: 2 } as const;
export const fontSize = { xs: 13, sm: 14, md: 16, lg: 19, xl: 24, xxl: 30, figure: 44 } as const;
export const fontWeight = { regular: 400, medium: 550, bold: 680 } as const;
export const lineHeight = { tight: 1.22, normal: 1.45, reading: 1.55 } as const;
// Two voices: the sans is fsh speaking, the serif is somebody else's words (a quote, a text from outside).
export const fontFamily = {
  sans: '"Source Sans 3 Variable", system-ui, "Noto Sans", sans-serif',
  serif: '"Source Serif 4 Variable", Georgia, "Noto Serif", serif',
  mono: '"Source Code Pro Variable", ui-monospace, Menlo, Consolas, monospace',
} as const;
export const duration = { fast: 120, normal: 200 } as const;
// The smallest control: 24 everywhere (WCAG 2.5.8), 44 on a touch screen.
export const target = { min: 24, control: 36, touch: 44 } as const;
// CSS cannot read a variable in @media or @container: the CSS writes these same numbers.
export const breakpoint = { tablet: 600, desktop: 1024 } as const;
export const layout = { content: 1240, rail: 196, reading: 680 } as const;

const palette = {
  white: "#ffffff",
  paper: "#f3f5f3",
  sheet: "#fbfcfb",
  gray150: "#e6eae7",
  gray250: "#d2d8d4",
  gray550: "#6a746f",
  gray650: "#515b56",
  ink: "#141a18",
  inkSoft: "#38423e",
  blue100: "#dcebf6",
  blue600: "#0b6ea8",
  blue800: "#0a5684",
  orange100: "#fbe6da",
  orange600: "#c24a10",
  orange800: "#983808",
  marker: "#ffe680",
  markerInk: "#4a3a00",
  red100: "#fbe4e6",
  red700: "#a51d33",

  night: "#0f1312",
  nightSheet: "#171b1a",
  night150: "#232928",
  night250: "#353d3b",
  night500: "#7f8a86",
  night350: "#a7b1ad",
  chalk: "#eaeeec",
  chalkSoft: "#cdd4d1",
  blueNight: "#16303f",
  blue400: "#4c9fd6",
  blue300: "#86c3ec",
  orangeNight: "#3d2415",
  orange400: "#e07a3c",
  orange300: "#f3a878",
  markerNight: "#5c4a07",
  markerChalk: "#ffeeb0",
  redNight: "#421a22",
  red300: "#ff9dab",
} as const;

export interface ColorTheme {
  bg: { canvas: string; surface: string; sunken: string; hover: string };
  text: { default: string; muted: string; onAction: string; onMark: string };
  border: { default: string; strong: string; ink: string; focus: string };
  action: { primary: string; primaryActive: string };
  /** The one meaning of color: which side the evidence is on. */
  evidence: {
    for: string;
    forText: string;
    forBg: string;
    against: string;
    againstText: string;
    againstBg: string;
    neutral: string;
  };
  /** The yellow marker: a match in a text, or something that waits for the owner. */
  mark: { bg: string; text: string };
  status: { danger: string; dangerBg: string };
}

export const themes = {
  light: {
    bg: { canvas: palette.paper, surface: palette.sheet, sunken: palette.gray150, hover: palette.gray150 },
    text: { default: palette.ink, muted: palette.gray650, onAction: palette.white, onMark: palette.markerInk },
    border: { default: palette.gray250, strong: palette.gray550, ink: palette.ink, focus: palette.ink },
    action: { primary: palette.ink, primaryActive: palette.inkSoft },
    evidence: {
      for: palette.blue600,
      forText: palette.blue800,
      forBg: palette.blue100,
      against: palette.orange600,
      againstText: palette.orange800,
      againstBg: palette.orange100,
      neutral: palette.gray550,
    },
    mark: { bg: palette.marker, text: palette.markerInk },
    status: { danger: palette.red700, dangerBg: palette.red100 },
  },
  dark: {
    bg: { canvas: palette.night, surface: palette.nightSheet, sunken: palette.night150, hover: palette.night150 },
    text: { default: palette.chalk, muted: palette.night350, onAction: palette.night, onMark: palette.markerChalk },
    border: { default: palette.night250, strong: palette.night500, ink: palette.chalk, focus: palette.chalk },
    action: { primary: palette.chalk, primaryActive: palette.chalkSoft },
    evidence: {
      for: palette.blue400,
      forText: palette.blue300,
      forBg: palette.blueNight,
      against: palette.orange400,
      againstText: palette.orange300,
      againstBg: palette.orangeNight,
      neutral: palette.night500,
    },
    mark: { bg: palette.markerNight, text: palette.markerChalk },
    status: { danger: palette.red300, dangerBg: palette.redNight },
  },
} satisfies Record<string, ColorTheme>;

export type ThemeName = keyof typeof themes;
