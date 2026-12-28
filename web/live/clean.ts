// The words of strangers in the answers, made safe to show in one place for all of them: no control
// character but tab and line end, no mark that turns the text around it, no half of a character.
// React shows every text as plain text; this is about what plain text can still do to its neighbours.

// eslint-disable-next-line no-control-regex -- these characters are what it is about
const HARMFUL = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g;

export const clean = (text: string) => text.replace(HARMFUL, " ").toWellFormed();

/** JSON as the page takes it: every text is cleaned, also the names in an object. */
export function parse(text: string): unknown {
  return JSON.parse(text, (_name, value: unknown) => {
    if (typeof value === "string") {
      return clean(value);
    }
    if (typeof value === "object" && value !== null && !Array.isArray(value)) {
      const entries = Object.entries(value);
      return entries.some(([name]) => clean(name) !== name) ? Object.fromEntries(entries.map(([name, one]) => [clean(name), one as unknown])) : value;
    }
    return value;
  });
}
