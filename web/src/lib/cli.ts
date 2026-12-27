import { execFile } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { promisify } from "node:util";
import type {
  AgentRun,
  ContentItem,
  ContentSegmentView,
  DedupDecision,
  DoctorReport,
  EmbedStatus,
  Envelope,
  ExploreQueueItem,
  KnowledgeCard,
  KnowledgeGap,
  Person,
  SearchResponse,
  PersonSkill,
  SkillItem,
  Source,
  StatsData,
  VocabTerm,
} from "./types";

const execFileAsync = promisify(execFile);

/**
 * Find the repository root (directory containing pyproject.toml and data/)
 */
export function getRepoRoot(): string {
  let curr = process.cwd();
  for (let i = 0; i < 5; i++) {
    if (fs.existsSync(path.join(curr, "pyproject.toml"))) {
      return curr;
    }
    const parent = path.dirname(curr);
    if (parent === curr) break;
    curr = parent;
  }
  return process.cwd();
}

/** Parse what the CLI printed: a JSON envelope, or plain text wrapped in a synthetic one. */
function toEnvelope<T>(args: string[], stdout: string, stderr = ""): Envelope<T> {
  const trimmed = stdout.trim();
  if (!trimmed) {
    throw new Error(`Empty response from CLI. stderr: ${stderr}`);
  }
  try {
    return JSON.parse(trimmed) as Envelope<T>;
  } catch {
    return { ok: true, command: args.join(" "), data: trimmed as unknown as T };
  }
}

// Read results are cached while the database file is unchanged (key: args + mtime of the db and its WAL), so repeated
// page loads cost nothing and a write by an agent is visible on the next request.
const cache = new Map<string, { at: number; value: Envelope<unknown> }>();
const CACHE_MAX = 300;
const READ_ONLY = /^(stats|doctor|audit|taxonomy|person classes|person coverage|query|schema|card (list|get|search)|person (list|get|cards|link list)|skill get|source (list|get)|content (list|get|view)|vocab (list|lookup)|run list|decision list|gap list|queue list|embed status|search)\b/;

/** Where the data is: `fsh home` decides, also from `.env`. Kept for ten minutes, so a page seldom waits for it. */
interface Places {
  home: string;
  db: string;
}
let places: { at: number; value: Promise<Places> } | null = null;
export function getPlaces(): Promise<Places> {
  if (!places || Date.now() - places.at > 600_000) {
    const value = spawnCli(["home"], 30000).then(({ stdout }) => toEnvelope<Places>(["home"], stdout).data);
    places = { at: Date.now(), value };
    value.catch(() => (places = null));
  }
  return places.value;
}

async function dbStamp(): Promise<string> {
  const { db: base } = await getPlaces();
  return ["", "-wal"].map((suffix) => {
    try {
      return String(fs.statSync(base + suffix).mtimeMs);
    } catch {
      return "0";
    }
  }).join(":");
}

/** The `fsh` of this checkout, else the one on PATH. It answers from its own helper process, which keeps the model in memory. */
function fshCommand(repoRoot: string): string {
  const own = path.join(repoRoot, ".venv", "bin", "fsh");
  return fs.existsSync(own) ? own : "fsh";
}

function spawnCli(args: string[], timeoutMs: number): Promise<{ stdout: string; stderr: string }> {
  const repoRoot = getRepoRoot();
  return execFileAsync(fshCommand(repoRoot), args, {
    cwd: repoRoot,
    timeout: timeoutMs,
    maxBuffer: 32 * 1024 * 1024,
    // A person looks at the dashboard. An agent gets no words that the browser has read, and a dashboard below an agent program counts as one.
    env: { ...process.env, FINSOCNET_HOME: repoRoot, FSH_ASKS: "person", PYTHONUNBUFFERED: "1" },
  });
}

/**
 * One option with its value as a single word. A value from a request that begins with `-` stays the value: as a word of its own
 * the CLI would read it as another option, such as `--db`.
 */
function option(flag: string, value: string | number): string {
  return `${flag}=${value}`;
}

/**
 * A word from a request that is no option. It comes last, behind `--`, so that the parser does not read it as one. `fsh` looks for
 * `--ui` and `--db` before it parses, so a word that begins with `-` gets a space in front: no id begins so, and a search ignores it.
 */
function plain(word: string): string[] {
  return ["--", word.startsWith("-") ? ` ${word}` : word];
}

/**
 * Execute a fsh CLI command and parse the JSON envelope. The group and the verb are always fixed text of this file; what comes
 * from a request goes through `option` or `plain`. No shell is involved.
 */
async function runCliCommand<T = unknown>(
  args: string[],
  timeoutMs: number = 30000
): Promise<Envelope<T>> {
  const stamp = args[0] === "kb" && READ_ONLY.test(args.slice(1).join(" ")) ? await dbStamp().catch(() => null) : null;
  const cacheable = stamp !== null;
  const key = `${stamp}|${args.join("\u0000")}`;
  if (cacheable) {
    const hit = cache.get(key);
    if (hit) return hit.value as Envelope<T>;
  }
  try {
    const { stdout, stderr } = await spawnCli(args, timeoutMs);
    const env = toEnvelope<T>(args, stdout, stderr);
    if (cacheable && env.ok) {
      if (cache.size >= CACHE_MAX) cache.delete(cache.keys().next().value as string);
      cache.set(key, { at: Date.now(), value: env });
    }
    return env;
  } catch (error: unknown) {
    const err = error as { stdout?: string; stderr?: string; message?: string };
    if (err.stdout) {
      try {
        return JSON.parse(err.stdout.trim()) as Envelope<T>;
      } catch {
        // Fall through
      }
    }
    return {
      ok: false,
      command: args.join(" "),
      data: null as unknown as T,
      error: {
        code: "EXEC_ERROR",
        message: err.stderr || err.message || "Failed to execute CLI command",
      },
    };
  }
}

/**
 * Run a fsh kb subcommand
 */
async function runKbCommand<T = unknown>(
  args: string[],
  timeoutMs: number = 30000
): Promise<Envelope<T>> {
  return runCliCommand<T>(["kb", ...args], timeoutMs);
}

// -------------------------------------------------------------
// High-Level Data Accessors
// -------------------------------------------------------------

export async function getStats(): Promise<StatsData> {
  const res = await runKbCommand<StatsData>(["stats"]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to load stats");
  }
  return res.data;
}

export async function getDoctor(): Promise<DoctorReport> {
  const res = await runKbCommand<DoctorReport>(["doctor"]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to run doctor check");
  }
  return res.data;
}

export async function getCards(params?: {
  limit?: number;
  person?: string;
  category?: string;
  status?: string;
  search?: string;
  newest?: boolean;
  kind?: string;
  domain?: string;
  evidence?: string;
}): Promise<KnowledgeCard[]> {
  if (params?.search && params.search.trim().length > 0) {
    const res = await runKbCommand<{ results: Array<{ card: KnowledgeCard }> }>([
      "card",
      "search",
      option("--text", params.search.trim()),
      option("--limit", params.limit || 50),
    ]);
    if (res.ok && res.data?.results) {
      return res.data.results.map((r) => r.card);
    }
  }

  const args = ["card", "list", option("--limit", params?.limit || 100)];
  if (params?.person) args.push(option("--person", params.person));
  if (params?.category) args.push(option("--category", params.category));
  if (params?.status) args.push(option("--status", params.status));
  if (params?.newest) args.push("--newest");
  if (params?.kind) args.push(option("--kind", params.kind));
  if (params?.domain) args.push(option("--domain", params.domain));
  if (params?.evidence) args.push(option("--evidence", params.evidence));

  const res = await runKbCommand<{ cards: KnowledgeCard[] }>(args);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to list cards");
  }
  return res.data.cards || [];
}

export async function getCard(id: number | string): Promise<KnowledgeCard> {
  const res = await runKbCommand<KnowledgeCard>([
    "card",
    "get",
    "--citations",
    "--links",
    "--history",
    ...plain(String(id)),
  ]);
  if (!res.ok) {
    throw new Error(res.error?.message || `Failed to get card ${id}`);
  }
  return res.data;
}

export async function getPersons(): Promise<Person[]> {
  const res = await runKbCommand<{ persons: Person[] }>(["person", "list", "--limit", "1000"]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to list persons");
  }
  return res.data.persons || [];
}

/** The static classifications with counts (`kb taxonomy`); keys like `cards.category`, `content.platform`, `skills.group`. */
export async function getTaxonomy(entity?: string): Promise<Record<string, unknown>> {
  const res = await runKbCommand<Record<string, unknown>>(["taxonomy", ...(entity ? [option("--entity", entity)] : [])]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to load taxonomy");
  }
  return res.data;
}

export interface PersonClass {
  id: string;
  group: string;
  label: string;
  hint: string;
  count: number;
}

/** The static classification of people (core/classes.py), with counts; `other` is the catch-all. */
export async function getPersonClasses(): Promise<PersonClass[]> {
  const res = await runKbCommand<{ classes: PersonClass[] }>(["person", "classes"]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to load person classes");
  }
  return res.data.classes || [];
}

export async function getPerson(id: string): Promise<Person> {
  const res = await runKbCommand<Person>(["person", "get", ...plain(id)]);
  if (!res.ok) {
    throw new Error(res.error?.message || `Failed to get person ${id}`);
  }
  return res.data;
}

export async function getPersonCards(
  id: string,
  category?: string
): Promise<{ person_id: string; total: number; categories: Record<string, KnowledgeCard[]> }> {
  const args = ["person", "cards"];
  if (category) args.push(option("--category", category));
  args.push(...plain(id));

  const res = await runKbCommand<{
    person_id: string;
    total: number;
    categories: Record<string, KnowledgeCard[]>;
  }>(args);
  if (!res.ok) {
    throw new Error(res.error?.message || `Failed to get cards for person ${id}`);
  }
  return res.data;
}

export async function getPersonRulebook(id: string): Promise<{
  markdown: string;
  skills: PersonSkill[];
}> {
  // First try structured skills
  const res = await runKbCommand<{ skills: PersonSkill[] }>(["skill", "get", ...plain(id)]);
  const skills = res.ok && res.data?.skills ? res.data.skills : [];

  // Get rendered strategy markdown
  const strategyRes = await runCliCommand<string>(["strategy", ...plain(id)]);
  const markdown = strategyRes.data || "";

  return { markdown, skills };
}

export async function getSources(params?: {
  platform?: string;
  person?: string;
  status?: string;
  kind?: string;
  medium?: string;
}): Promise<Source[]> {
  const args = ["source", "list", "--limit", "1000"];
  if (params?.platform) args.push(option("--platform", params.platform));
  if (params?.person) args.push(option("--person", params.person));
  if (params?.status) args.push(option("--status", params.status));
  if (params?.kind) args.push(option("--kind", params.kind));
  if (params?.medium) args.push(option("--medium", params.medium));

  const res = await runKbCommand<{ sources: Source[] }>(args);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to list sources");
  }
  return res.data.sources || [];
}

export async function getSource(id: string): Promise<Source> {
  const res = await runKbCommand<Source>(["source", "get", ...plain(id)]);
  if (!res.ok) {
    throw new Error(res.error?.message || `Failed to get source ${id}`);
  }
  return res.data;
}

export async function getContentList(params?: {
  limit?: number;
  platform?: string;
  status?: string;
  person?: string;
  source?: string;
  type?: string;
  medium?: string;
}): Promise<ContentItem[]> {
  const args = ["content", "list", option("--limit", params?.limit || 50)];
  if (params?.platform) args.push(option("--platform", params.platform));
  if (params?.status) args.push(option("--status", params.status));
  if (params?.person) args.push(option("--person", params.person));
  if (params?.source) args.push(option("--source", params.source));
  if (params?.type) args.push(option("--type", params.type));
  if (params?.medium) args.push(option("--medium", params.medium));

  const res = await runKbCommand<{ contents: ContentItem[] }>(args);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to list content");
  }
  return res.data.contents || [];
}

export async function getContent(id: string): Promise<ContentItem> {
  const res = await runKbCommand<ContentItem>(["content", "get", ...plain(id)]);
  if (!res.ok) {
    throw new Error(res.error?.message || `Failed to get content ${id}`);
  }
  return res.data;
}

export async function getContentView(
  id: string,
  fromSeq: number = 0,
  toSeq?: number
): Promise<ContentSegmentView> {
  const args = ["content", "view", option("--from-seq", fromSeq)];
  if (toSeq !== undefined) {
    args.push(option("--to-seq", toSeq));
  }
  args.push(...plain(id));
  const res = await runKbCommand<ContentSegmentView>(args);
  if (!res.ok) {
    throw new Error(res.error?.message || `Failed to view content ${id}`);
  }
  return res.data;
}

export async function getSkills(): Promise<SkillItem[]> {
  const repoRoot = getRepoRoot();
  const skillsDir = path.join(repoRoot, ".agents", "skills");
  const items: SkillItem[] = [];
  // Groups are the static classification of skills (core/taxonomy.py), not a list kept in the UI.
  const tax = (await getTaxonomy("skills").catch(() => ({}))) as { _skill_group?: Record<string, string> };
  const groupOf = tax._skill_group || {};

  if (fs.existsSync(skillsDir)) {
    const entries = fs.readdirSync(skillsDir, { withFileTypes: true });
    for (const ent of entries) {
      if (!ent.isDirectory()) continue;
      const skillName = ent.name;
      const skillMdPath = path.join(skillsDir, skillName, "SKILL.md");
      let description = "";
      let version = "2.0.0";

      if (fs.existsSync(skillMdPath)) {
        try {
          const content = fs.readFileSync(skillMdPath, "utf-8");
          const descMatch = content.match(/description:\s*([^\n]+)/);
          if (descMatch) description = descMatch[1].trim();

          const verMatch = content.match(/version:\s*"?([^"\n]+)"?/);
          if (verMatch) version = verMatch[1].trim();
        } catch {
          // ignore
        }
      }

      const categoryGroup = groupOf[skillName] || "Other";
      const type: SkillItem["type"] = categoryGroup === "Knowledge core" || categoryGroup === "People" ? "core" : categoryGroup === "Loop" || categoryGroup === "Access" ? "orchestration" : "platform";

      items.push({
        name: skillName,
        type,
        version,
        description,
        path: path.relative(repoRoot, skillMdPath),
        categoryGroup,
      });
    }
  }

  // Sort by categoryGroup then name
  return items.sort((a, b) => {
    if (a.categoryGroup !== b.categoryGroup) {
      return (a.categoryGroup || "").localeCompare(b.categoryGroup || "");
    }
    return a.name.localeCompare(b.name);
  });
}

export async function getSkillDetail(name: string): Promise<{
  name: string;
  markdown: string;
  platformNotes?: string;
}> {
  if (!/^[a-z0-9][a-z0-9_-]*$/i.test(name)) throw new Error(`no skill is called ${name}`); // it becomes part of a path
  const repoRoot = getRepoRoot();
  const skillDir = path.join(repoRoot, ".agents", "skills", name);
  const skillMdPath = path.join(skillDir, "SKILL.md");
  const notesPath = path.join(skillDir, "references", "platform_notes.md");

  let markdown = "";
  let platformNotes: string | undefined;

  if (fs.existsSync(skillMdPath)) {
    markdown = fs.readFileSync(skillMdPath, "utf-8");
  }
  if (fs.existsSync(notesPath)) {
    platformNotes = fs.readFileSync(notesPath, "utf-8");
  }

  return { name, markdown, platformNotes };
}

export async function getVocab(facet?: string): Promise<VocabTerm[]> {
  const args = ["vocab", "list"];
  if (facet) args.push(option("--facet", facet));

  const res = await runKbCommand<{ terms: VocabTerm[] }>(args);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to list vocabulary");
  }
  return res.data.terms || [];
}

export async function lookupVocab(phrase: string): Promise<VocabTerm[]> {
  const res = await runKbCommand<{ matches: VocabTerm[] }>([
    "vocab",
    "lookup",
    option("--limit", 15),
    ...plain(phrase),
  ]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to lookup vocabulary");
  }
  return res.data.matches || [];
}

export async function getRuns(limit: number = 50): Promise<AgentRun[]> {
  const res = await runKbCommand<{ runs: AgentRun[] }>([
    "run",
    "list",
    option("--limit", limit),
  ]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to list runs");
  }
  return res.data.runs || [];
}

export async function getDecisions(limit: number = 50): Promise<DedupDecision[]> {
  const res = await runKbCommand<{ decisions: DedupDecision[] }>([
    "decision",
    "list",
    option("--limit", limit),
  ]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to list decisions");
  }
  return res.data.decisions || [];
}

export async function getGaps(): Promise<KnowledgeGap[]> {
  const res = await runKbCommand<{ gaps: KnowledgeGap[] }>(["gap", "list"]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to list gaps");
  }
  return res.data.gaps || [];
}

export async function getQueue(): Promise<ExploreQueueItem[]> {
  const res = await runKbCommand<{ items: ExploreQueueItem[] }>(["queue", "list"]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to list queue");
  }
  return res.data.items || [];
}

// -------------------------------------------------------------
// Unified search (cards, content text, persons, rulebooks)
// -------------------------------------------------------------

export interface SearchParams {
  q: string;
  types?: string[];
  mode?: string;
  limit?: number;
  filters?: Record<string, string | string[] | undefined>;
}

const SEARCH_FLAGS: Record<string, string> = {
  kind: "--kind",
  category: "--category",
  domain: "--domain",
  horizon: "--horizon",
  evidence_min: "--evidence-min",
  person: "--person",
  instrument: "--instrument",
  min_persons: "--min-persons",
  platform: "--platform",
  content_type: "--content-type",
  since: "--since",
  language: "--language",
  status: "--status",
};

export async function searchAll(params: SearchParams): Promise<{ data: SearchResponse; warnings: string[] }> {
  const args = ["search", option("--limit", params.limit ?? 40), option("--mode", params.mode ?? "auto")];
  if (params.types && params.types.length > 0) args.push(option("--types", params.types.join(",")));
  for (const [key, flag] of Object.entries(SEARCH_FLAGS)) {
    const v = params.filters?.[key];
    if (v === undefined || v === "" || (Array.isArray(v) && v.length === 0)) continue;
    for (const one of Array.isArray(v) ? v : [v]) args.push(option(flag, one));
  }
  args.push(...plain(params.q));
  // The first semantic query loads the embedding model, so allow more time than the default.
  const res = await runKbCommand<SearchResponse>(args, 90000);
  if (!res.ok) {
    throw new Error(res.error?.message || "Search failed");
  }
  return { data: res.data, warnings: res.warnings || [] };
}

export async function getEmbedStatus(): Promise<EmbedStatus> {
  const res = await runKbCommand<EmbedStatus>(["embed", "status"]);
  if (!res.ok) {
    throw new Error(res.error?.message || "Failed to read embedding status");
  }
  return res.data;
}
