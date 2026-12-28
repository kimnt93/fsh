import type { Site } from "../../contract/fsh";

export type Row = Site;

/** So many calls has one session of the reading agent (`CALLS` in fsh/agent/launch.py). */
export const CALLS = 40;

export interface NextCommand {
  note: string;
  text: string;
  /** What else the command does. */
  also?: string;
}

/** What the owner can type next about a site; a screen never does it. */
export function commandFor(site: Row, today: string): NextCommand {
  const ended = site.login_ends !== null && site.login_ends < today;
  const missing = site.login === "needed" && site.login_ends === null;
  // An ended login stops a site, and only a new import lifts that stop.
  if (site.state !== "on" && (ended || missing)) {
    return {
      note: "Export the cookies of this site in your browser, then type",
      text: `fsh site import ${site.site} cookies.txt`,
      also: "It shows the warning first, and also turns the site on.",
    };
  }
  if (site.state === "stopped") {
    return { note: "After you have looked at the site", text: `fsh site resume ${site.site}` };
  }
  return site.state === "off" ? { note: "Shows its warning first", text: `fsh site on ${site.site}` } : { note: "To stop reading it", text: `fsh site off ${site.site}` };
}
