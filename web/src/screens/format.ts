import type { CardKind, ClaimSide, EvidenceLevel, Support, Why } from "../contract/fsh";
import type { ClaimLine } from "../primitives";

// How the dashboard writes what the commands answer. English only, days in UTC.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-11-03T…" as "3 Nov 2026". */
export function day(iso: string): string {
  const [year = "", month = "", date = ""] = iso.slice(0, 10).split("-");
  return `${Number(date)} ${MONTHS[Number(month) - 1] ?? month} ${year}`;
}

/** "2026-11" as "Nov 2026". */
export function monthName(month: string): string {
  const [year = "", number = ""] = month.split("-");
  return `${MONTHS[Number(number) - 1] ?? number} ${year}`;
}

/** "2026-12-01T07:30:00Z" as "1 Dec, 07:30". */
export function moment(iso: string): string {
  return `${day(iso).replace(/ \d{4}$/, "")}, ${iso.slice(11, 16)}`;
}

export const count = (value: number) => value.toLocaleString("en-US");

export const some = (value: number, one: string, many = `${one}s`) => `${count(value)} ${value === 1 ? one : many}`;

/** A name from the vocabulary for people: "trade_management" as "trade management". */
export const plain = (name: string) => name.replaceAll("_", " ");

export const capital = (text: string) => `${text.charAt(0).toUpperCase()}${text.slice(1)}`;

const KINDS: Record<CardKind, string> = {
  rule: "Rule",
  setup: "Setup",
  observation: "Observation",
  mechanism: "Mechanism",
  definition: "Definition",
  metric: "Metric",
  practice: "Practice",
};
export const kindName = (kind: CardKind) => KINDS[kind];

/** What a statement of this level counts before its age. */
export const EVIDENCE: readonly { level: EvidenceLevel; weight: number; means: string }[] = [
  { level: "anecdotal", weight: 5, means: "a story about one case" },
  { level: "claimed", weight: 10, means: "said without numbers to check" },
  { level: "backtested", weight: 20, means: "counted on past prices" },
  { level: "audited", weight: 30, means: "checked by somebody else" },
];

/** On which side the evidence of a card is. */
export function sideOf(value: number | null): ClaimSide {
  return value === null || value === 50 ? "none" : value > 50 ? "for" : "against";
}

/** "3 people for, 1 against". */
export function people(support: Support): string {
  const pro = some(support.people_for, "person", "people");
  return support.people_against === 0 ? `${pro} for` : `${pro} for, ${count(support.people_against)} against`;
}

/** Where in a text a quote stands: "at 12:05", "page 14", or nothing. */
export function placeOf(place: Why["place"]): string | null {
  if (place.page !== undefined) {
    return `page ${place.page}`;
  }
  if (place.start_sec === undefined) {
    return null;
  }
  const [hours, minutes, seconds] = [Math.floor(place.start_sec / 3600), Math.floor(place.start_sec / 60) % 60, place.start_sec % 60];
  const two = (value: number) => String(value).padStart(2, "0");
  return `at ${hours > 0 ? `${hours}:${two(minutes)}` : minutes}:${two(seconds)}`;
}

/** The claim cut before the words of its grammar, so that each condition and step has a line. */
export function claimLines(claim: string): ClaimLine[] {
  return claim
    .split(/\s+(?=(?:AND|OR|THEN|UNTIL|WHEN|UNLESS)\s)|^(?=IF\s)/)
    .filter(Boolean)
    .map((part) => {
      const word = /^(IF|AND|OR|THEN|UNTIL|WHEN|UNLESS)\s+(.*)$/s.exec(part);
      return word ? { word: word[1] ?? "", text: word[2] ?? "" } : { word: "", text: part };
    });
}

/** 5025 seconds as "1 h 24 min". */
export function duration(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) {
    return `${seconds} s`;
  }
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/** Days between two days; negative when `to` is earlier. */
export const daysBetween = (from: string, to: string) => Math.round((Date.parse(to.slice(0, 10)) - Date.parse(from.slice(0, 10))) / 86_400_000);

/** Control and format characters: they show nothing, and in a terminal they do something. */
const UNSEEN = /[\p{Cc}\p{Cf}]+/gu;

/** Words as a command takes them: on one line, and nothing in them that is not seen. */
export const flat = (text: string) => text.replace(UNSEEN, " ").trim();

/** A text as one word of a shell command, read alike by bash, dash and fish: `'` and `\` stand outside the quotes, each behind a backslash. */
export const shellWord = (text: string) => `'${text.replace(UNSEEN, " ").replace(/['\\]/g, "'\\$&'")}'`;

/** A name in a command: as it is where a shell takes it as nothing else, else in quotes. Letters of any language are plain to a shell; one that nobody sees is not bare. */
export const word = (name: string) => (/^(?!.*\p{DI})[\p{L}\p{N}_.][\p{L}\p{N}_.:-]*$/u.test(name) ? name : shellWord(name));
