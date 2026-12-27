import {
  CommandError,
  type AgentSession,
  type Answer,
  type Audit,
  type Card,
  type CardGap,
  type CardWhy,
  type Category,
  type Contradiction,
  type ContradictionGap,
  type ContradictionSide,
  type Decision,
  type FshApi,
  type Gap,
  type Graph,
  type GraphEdge,
  type GraphNode,
  type GraphQuery,
  type HelperStatus,
  type Hit,
  type ImproveStatus,
  type Month,
  type Person,
  type PersonCardGap,
  type PersonGap,
  type PersonCard,
  type QueueItem,
  type ReviewQueue,
  type Rulebook,
  type Run,
  type SearchQuery,
  type SearchResult,
  type Sites,
  type Stats,
  type StatsGap,
  type Why,
  type WhyGap,
} from "../contract/fsh";
import { ageShare, dayNumber, hasLiveQuote, parts, speaker, supportOf, weightOf } from "./support";
import {
  TODAY,
  address,
  termLabels,
  type WorldCard,
  type WorldContradiction,
  type WorldLink,
  type WorldPerson,
  type WorldQuote,
  type WorldText,
} from "./world";

// One invented store and the answers of the `fsh` commands about it, at once and without a wait
// (api.ts adds the waiting). Everything is worked out from the same cards, so the numbers agree
// from screen to screen.

export interface World {
  people: WorldPerson[];
  texts: WorldText[];
  cards: WorldCard[];
  links: WorldLink[];
  contradictions: WorldContradiction[];
  helper: HelperStatus;
  runs: Run[];
  gaps: Gap[];
  sites: Sites;
  queue: { items: QueueItem[]; total: number };
  sessions: AgentSession[];
  reviews: ReviewQueue;
  improve: ImproveStatus;
  rulebooks: Record<string, Rulebook[]>;
  /** Counts of a store that is larger than what the mock holds. */
  counts?: { tables: Record<string, number>; cards_by_support: StatsGap["cards_by_support"] };
  /** A graph that is given as it is, for the largest answer. */
  graph?: Graph;
}

type Sync<F> = F extends (...args: infer A) => Promise<Answer<infer T>> ? (...args: A) => T : never;
/** The same calls as the contract, answered at once. */
export type Store = { [K in keyof FshApi]: Sync<FshApi[K]> };

const monthEnd = (month: string) => {
  const [year = 0, number = 1] = month.split("-").map(Number);
  return new Date(Date.UTC(year, number, 0)).toISOString().slice(0, 10);
};

function monthsUntilToday(first: string): string[] {
  const out: string[] = [];
  let [year = 2026, month = 1] = first.split("-").map(Number);
  for (;;) {
    const name = `${year}-${String(month).padStart(2, "0")}`;
    if (name > TODAY.slice(0, 7)) {
      return out;
    }
    out.push(name);
    [year, month] = month === 12 ? [year + 1, 1] : [year, month + 1];
  }
}

/** Words that say nothing about what is searched. */
const SMALL_WORDS = new Set(["the", "and", "for", "with", "from", "that", "this", "are", "was", "has", "have", "how", "what", "when", "why", "who", "does", "your", "you", "not"]);

export function createStore(world: World): Store {
  const people = new Map(world.people.map((one) => [one.id, one]));
  const texts = new Map(world.texts.map((one) => [one.id, one]));
  const cards = new Map(world.cards.map((one) => [one.id, one]));
  const reviews = structuredClone(world.reviews);
  const taken = new Map<string, () => void>();

  const textOf = (id: string): WorldText => {
    const text = texts.get(id);
    if (!text) {
      throw new Error(`the mock store has no text ${id}`);
    }
    return text;
  };
  const dayOf = (id: string) => textOf(id).day;
  const cardOf = (id: number): WorldCard => {
    const card = cards.get(id);
    if (!card) {
      throw new CommandError("NOT_FOUND", `card ${id} not found`);
    }
    return card;
  };
  const opposed = (id: number) =>
    world.contradictions.flatMap((open) => {
      const other = open.a === id ? open.b : open.b === id ? open.a : undefined;
      return other === undefined ? [] : [{ card: cardOf(other), open }];
    });
  const partsOn = (card: WorldCard, day: string) => parts(card, opposed(card.id), dayOf, day);
  const support = (card: WorldCard, day = TODAY) => supportOf(partsOn(card, day), hasLiveQuote(card, day));
  const counts = (card: WorldCard) => ({
    citations: card.quotes.filter((quote) => !quote.takenBack).length,
    persons: new Set(card.quotes.map(speaker).filter(Boolean)).size,
    contents: new Set(card.quotes.map((quote) => quote.text)).size,
    contradictions: opposed(card.id).length,
  });
  const cardsOf = (id: string) => world.cards.filter((card) => card.quotes.some((quote) => speaker(quote) === id));

  function plain(card: WorldCard): Card {
    const { quotes, level, created, ...rest } = card;
    return {
      ...rest,
      evidence_level: level,
      status: hasLiveQuote(card, TODAY) ? "active" : "suspended",
      merged_into: null,
      notes: null,
      created_at: `${created}T08:12:00Z`,
      stats: counts(card),
      support: support(card),
    };
  }

  function why(card: WorldCard, quote: WorldQuote): Why & WhyGap {
    const text = textOf(quote.text);
    const known = quote.person === null ? undefined : people.get(quote.person);
    const settled = quote.settledBy !== "agent";
    const video = text.type === "video" || text.type === "podcast";
    const days = dayNumber(TODAY) - dayNumber(text.day);
    const url = new URL(text.url);
    if (video) {
      url.searchParams.set("t", `${quote.at}s`);
    }
    return {
      citation_id: quote.id,
      quote: quote.quote,
      stance: quote.stance,
      quote_verified: true,
      content_id: quote.text,
      title: text.title,
      link: url.toString(),
      place: {
        segment_seq: Math.floor(quote.at / 60),
        ...(video ? { start_sec: quote.at, end_sec: quote.at + 20 } : {}),
        ...((text.type === "paper" || text.type === "book") && quote.at > 0 ? { page: quote.at } : {}),
      },
      day_said: text.day,
      day_given_by_source: text.day,
      day_stored: `${quote.stored}T08:12:00Z`,
      logged_in_browser: false,
      person: {
        id: settled ? quote.person : null,
        name: known?.name ?? null,
        handle: quote.handle ?? null,
        role: text.owner === quote.person ? "owner" : "guest",
        link: settled ? "confirmed" : "needs_review",
        settled_by: settled ? quote.settledBy : null,
      },
      counts: {
        side: quote.takenBack ? null : quote.stance === "supports" ? "for" : "against",
        person: speaker(quote),
        evidence_level: quote.level,
        days_old: days,
        age_share: ageShare(card.kind, days),
        weight: quote.takenBack ? 0 : weightOf(quote, card.kind, text.day, TODAY),
      },
      taken_back: quote.takenBack ?? null,
    };
  }

  function side(id: number): ContradictionSide {
    const card = cardOf(id);
    return { id, kind: card.kind, claim: card.claim, conditions: card.conditions, support: support(card) };
  }

  function contradiction(row: WorldContradiction): Contradiction & ContradictionGap {
    return {
      id: row.id,
      state: row.state,
      since: row.since,
      days: dayNumber(TODAY) - dayNumber(row.since),
      by: "agent",
      reason: row.reason,
      a: side(row.a),
      b: side(row.b),
      when_a: row.whenA,
      when_b: row.whenB,
    };
  }

  function card(id: number): CardWhy & CardGap {
    const found = cardOf(id);
    return {
      ...plain(found),
      why: found.quotes
        .map((quote) => why(found, quote))
        .sort((a, b) => Number(a.taken_back !== null) - Number(b.taken_back !== null) || b.day_said.localeCompare(a.day_said)),
      links: world.links
        .filter((link) => link.from === id || link.to === id)
        .map((link) => {
          const other = cardOf(link.from === id ? link.to : link.from);
          return {
            from_card: link.from,
            to_card: link.to,
            relation: link.relation,
            rationale: link.rationale,
            other: { id: other.id, subject: other.subject, support: support(other) },
          };
        }),
      parts: partsOn(found, TODAY)
        .map((part) => ({
          side: part.side,
          person: part.person === null ? null : { id: part.person, name: people.get(part.person)?.name ?? part.person },
          evidence_level: part.level,
          weight: part.weight,
          through_card: part.through,
        }))
        .sort((a, b) => b.weight - a.weight),
    };
  }

  function nodeOf(id: string): GraphNode {
    const at = id.indexOf(":");
    const [type, key] = [id.slice(0, at), id.slice(at + 1)];
    if (type === "card") {
      const found = cardOf(Number(key));
      return { id, type, label: found.subject, value: support(found).value };
    }
    const label =
      type === "person" ? people.get(key)?.name : type === "term" ? termLabels[key] : type === "content" ? texts.get(key)?.title : undefined;
    if (label === undefined || (type !== "person" && type !== "term" && type !== "content")) {
      throw new CommandError("NOT_FOUND", `${id} not found`);
    }
    return { id, type, label, value: null };
  }

  function timeline(node: string) {
    const root = nodeOf(node);
    const key = node.slice(node.indexOf(":") + 1);
    const mine =
      root.type === "card"
        ? [cardOf(Number(key))]
        : world.cards.filter((one) =>
            root.type === "person"
              ? one.quotes.some((quote) => speaker(quote) === key)
              : root.type === "term"
                ? one.terms.includes(key)
                : one.quotes.some((quote) => quote.text === key),
          );
    const theirs = (one: WorldCard) =>
      one.quotes.filter(
        (quote) =>
          !quote.takenBack && (root.type === "person" ? speaker(quote) === key : root.type === "content" ? quote.text === key : true),
      );
    const quotes = mine.flatMap(theirs);
    const first = quotes.map((quote) => quote.stored).sort()[0] ?? TODAY;
    let before = new Map<number, number | null>();
    const months = monthsUntilToday(first).map((month): Month => {
      const inMonth = quotes.filter((quote) => quote.stored.startsWith(month));
      const end = monthEnd(month) < TODAY ? monthEnd(month) : TODAY;
      const now = new Map(mine.map((one) => [one.id, support(one, end).value]));
      const changed = [...now].filter(([id, value]) => value !== null && value !== before.get(id)).length;
      before = now;
      const pro = inMonth.filter((quote) => quote.stance === "supports").length;
      return {
        month,
        for: pro,
        against: inMonth.length - pro,
        ...(root.type === "card" ? { support: [...now.values()][0] ?? null } : { changed }),
      };
    });
    return { node: root, months };
  }

  function edges(): GraphEdge[] {
    const out: GraphEdge[] = [];
    const add = (a: string, b: string, kind: GraphEdge["kind"], since: string) => {
      const known = out.find((edge) => edge.a === a && edge.b === b && edge.kind === kind);
      if (known) {
        known.n += 1;
        known.since = since < known.since ? since : known.since;
      } else {
        out.push({ a, b, kind, n: 1, since });
      }
    };
    const saying = new Map<number, Set<string>>();
    for (const one of world.cards) {
      const node = `card:${one.id}`;
      for (const quote of one.quotes.filter((each) => !each.takenBack)) {
        const who = speaker(quote);
        if (who !== null && quote.stance === "supports") {
          add(`person:${who}`, node, "said", dayOf(quote.text));
          saying.set(one.id, (saying.get(one.id) ?? new Set()).add(who));
        }
        add(node, `content:${quote.text}`, "from", dayOf(quote.text));
      }
      for (const term of one.terms) {
        add(node, `term:${term}`, "about", one.created);
      }
      const both = [...(saying.get(one.id) ?? [])].sort();
      both.forEach((a, index) => {
        for (const b of both.slice(index + 1)) {
          add(`person:${a}`, `person:${b}`, "agrees", one.created);
        }
      });
    }
    for (const text of world.texts) {
      if (text.owner !== null) {
        add(`person:${text.owner}`, `content:${text.id}`, "owns", text.day);
      }
    }
    for (const link of world.links) {
      add(`card:${link.from}`, `card:${link.to}`, link.relation, cardOf(link.from).created);
    }
    for (const row of world.contradictions.filter((each) => each.state === "open")) {
      for (const a of saying.get(row.a) ?? []) {
        for (const b of saying.get(row.b) ?? []) {
          add(`person:${a}`, `person:${b}`, "disagrees", row.since);
        }
      }
    }
    return out;
  }
  let drawn: GraphEdge[] | undefined;
  reviews.contradictions = world.contradictions.filter((row) => row.state === "open").map(contradiction);

  function graph({ node, depth, from, to, limit }: GraphQuery): Graph {
    const root = world.graph && node === world.graph.nodes[0]?.id ? world.graph.nodes[0] : nodeOf(node);
    if (world.graph && root === world.graph.nodes[0]) {
      const { nodes, edges: lines } = world.graph;
      if (depth === 2) {
        return world.graph;
      }
      const own = lines.filter((edge) => edge.a === root.id || edge.b === root.id);
      const touching = new Set([root.id, ...own.flatMap((edge) => [edge.a, edge.b])]);
      return { nodes: nodes.filter((one) => touching.has(one.id)), edges: own, cut: false, total: touching.size };
    }
    drawn ??= edges();
    const inside = drawn.filter((edge) => (from === undefined || edge.since >= from) && (to === undefined || edge.since <= to));
    const strength = (ids: Set<string>) => {
      const found = new Map<string, number>();
      for (const edge of inside) {
        for (const [here, there] of [
          [edge.a, edge.b],
          [edge.b, edge.a],
        ] as const) {
          if (ids.has(here) && !ids.has(there)) {
            found.set(there, Math.max(found.get(there) ?? 0, edge.n));
          }
        }
      }
      return [...found].sort(([a, m], [b, n]) => n - m || a.localeCompare(b)).map(([id]) => id);
    };
    const near = strength(new Set([root.id]));
    const far = depth === 2 ? strength(new Set([root.id, ...near])) : [];
    const all = [root.id, ...near, ...far];
    const shown = new Set(all.slice(0, limit));
    const close = new Set([root.id, ...near]);
    return {
      nodes: [...shown].map(nodeOf),
      edges: inside.filter(
        (edge) =>
          shown.has(edge.a) &&
          shown.has(edge.b) &&
          (edge.a === root.id || edge.b === root.id || (depth === 2 && (close.has(edge.a) || close.has(edge.b)))),
      ),
      cut: all.length > shown.size,
      total: all.length,
    };
  }

  function stats(): Stats & StatsGap {
    const quotes = world.cards.flatMap((one) => one.quotes);
    const byCategory: Partial<Record<Category, number>> = {};
    const bySupport = Array.from({ length: 10 }, (_, tens) => ({ from: tens * 10, cards: 0 }));
    for (const one of world.cards) {
      byCategory[one.category] = (byCategory[one.category] ?? 0) + 1;
      const value = support(one).value;
      const bin = value === null ? undefined : bySupport[Math.min(9, Math.floor(value / 10))];
      if (bin) {
        bin.cards += 1;
      }
    }
    const pending = world.queue.total;
    return {
      tables: world.counts?.tables ?? {
        knowledge_cards: world.cards.length,
        card_citations: quotes.length,
        persons: world.people.length,
        contents: world.texts.length,
        vocabulary: new Set(world.cards.flatMap((one) => one.terms)).size,
      },
      contents_by_status: { processed: world.texts.length },
      cards_by_status: { active: world.cards.length },
      cards_by_category: byCategory,
      open_gaps: world.gaps.filter((gap) => gap.status === "open").length,
      queue_by_status: { pending },
      cards_by_support: world.counts?.cards_by_support ?? bySupport,
    };
  }

  function audit(): Audit {
    return {
      contradictions: {
        open: world.contradictions.filter((row) => row.state === "open").length,
        explained: world.contradictions.filter((row) => row.state === "explained").length,
        withdrawn: 0,
      },
      people_review: {
        wait_for_an_agent: reviews.for_an_agent,
        wait_for_the_owner: reviews.waiting.person,
        owner_minutes_last_7_days: world.improve.owner_minutes.at(-1)?.minutes ?? 0,
      },
    };
  }

  function search(query: SearchQuery): SearchResult {
    const typed = query.text.toLowerCase().split(/[^\p{L}\p{N}%]+/u).filter(Boolean);
    const telling = typed.filter((word) => word.length > 2 && !SMALL_WORDS.has(word));
    const words = telling.length > 0 ? telling : typed;
    const matches = (value: string) => {
      const lower = value.toLowerCase();
      return words.filter((word) => new RegExp(`(^|[^\\p{L}\\p{N}])${word}`, "u").test(lower)).length;
    };
    const mark = (value: string) =>
      words.length === 0
        ? value
        : value.replace(new RegExp(`(?<![\\p{L}\\p{N}])(?:${words.join("|")})[\\p{L}\\p{N}]*`, "giu"), (found) => `«${found}»`);
    const levels = ["anecdotal", "claimed", "backtested", "audited"];
    const found: Hit[] = [];
    const push = (hits: { hit: Omit<Hit, "ranks" | "relevance" | "score">; lex: number; vec: number }[], prior: number) => {
      const byLex = hits.filter((one) => one.lex > 0).sort((a, b) => b.lex - a.lex);
      const byVec = [...hits].sort((a, b) => b.vec - a.vec);
      const scored = hits.map((one) => {
        const [lex, vec] = [byLex.indexOf(one) + 1, byVec.indexOf(one) + 1];
        return { ...one.hit, ranks: { ...(lex > 0 ? { lex } : {}), vec }, score: 2 / (60 + vec) + (lex > 0 ? 1 / (60 + lex) : 0) };
      });
      const best = Math.max(...scored.map((one) => one.score));
      found.push(...scored.map((one) => ({ ...one, relevance: Math.round((one.score / best) * prior * 100) / 100 })));
    };
    if (words.length > 0) {
      const wanted = world.cards.filter(
        (one) =>
          (query.kind === undefined || one.kind === query.kind) &&
          (query.category === undefined || one.category === query.category) &&
          (query.evidence_min === undefined || levels.indexOf(one.level) >= levels.indexOf(query.evidence_min)) &&
          (query.min_persons === undefined || counts(one).persons >= query.min_persons),
      );
      push(
        wanted
          .map((one) => {
            const said = one.quotes.map((quote) => quote.quote).join(" ");
            const lex = matches(one.subject) * 3 + matches(one.claim) * 2 + matches(said);
            const all = matches(`${one.subject} ${one.claim} ${said}`) === words.length;
            return {
              keep: lex > 0 && (all || matches(one.subject) * 2 >= words.length),
              lex,
              vec: lex * 2 + (one.id < 60 ? 3 : 0) + one.quotes.length / 10,
              hit: {
                type: "cards" as const,
                id: String(one.id),
                title: one.subject,
                snippet: mark(one.claim),
                meta: {
                  kind: one.kind,
                  category: one.category,
                  evidence_level: one.level,
                  persons: counts(one).persons,
                  citations: counts(one).citations,
                  who: [...new Set(one.quotes.map((quote) => people.get(quote.person ?? "")?.name ?? quote.handle ?? ""))].filter(Boolean).slice(0, 3),
                  support: support(one),
                },
              },
            };
          })
          .filter((one) => one.keep),
        1,
      );
      push(
        world.people
          .map((one) => ({
            lex: matches(one.name) * 4 + matches(one.bio) + matches(one.affiliation ?? ""),
            vec: matches(one.name) * 4 + matches(one.bio),
            hit: {
              type: "persons" as const,
              id: one.id,
              title: one.name,
              snippet: mark(one.bio),
              meta: { cards: cardsOf(one.id).length, profession: one.profession, affiliation: one.affiliation },
            },
          }))
          .filter((one) => one.lex > 0),
        0.88,
      );
      push(
        world.texts
          .map((one) => {
            const quote = world.cards.flatMap((each) => each.quotes).find((each) => each.text === one.id && matches(each.quote) > 0);
            const lex = matches(one.title) * 2 + (quote ? matches(quote.quote) : 0);
            return {
              lex,
              vec: lex,
              hit: {
                type: "contents" as const,
                id: one.id,
                title: one.title,
                snippet: mark(quote?.quote ?? one.title),
                url: one.url,
                meta: { platform: one.platform, content_type: one.type, published_at: one.day, who: [people.get(one.owner ?? "")?.name ?? ""].filter(Boolean) },
              },
            };
          })
          .filter((one) => one.lex > 0),
        0.8,
      );
      push(
        Object.entries(world.rulebooks)
          .flatMap(([id, books]) => books.map((book) => ({ id, book, who: people.get(id)?.name ?? id })))
          .map(({ id, book, who }) => {
            const lex = matches(book.title) * 2 + matches(book.summary ?? "") + matches(book.rules.map((rule) => rule.rule).join(" "));
            return {
              lex,
              vec: lex,
              hit: {
                type: "skills" as const,
                id: `${id}/${book.category}`,
                title: `${who}: ${book.title}`,
                snippet: mark(book.summary ?? ""),
                meta: { person_id: id, person: who, category: book.category },
              },
            };
          })
          .filter((one) => one.lex > 0),
        0.92,
      );
    }
    const facets = { cards: 0, persons: 0, contents: 0, skills: 0 };
    for (const hit of found) {
      facets[hit.type] += 1;
    }
    const results = found
      .filter((hit) => query.types.length === 0 || query.types.includes(hit.type))
      .sort((a, b) => b.relevance - a.relevance)
      .slice(0, query.limit);
    return { query: query.text, mode: "hybrid", total: results.length, facets, results };
  }

  function person(id: string): Person & PersonGap {
    const one = people.get(id);
    if (!one) {
      throw new CommandError("NOT_FOUND", `person ${id} not found`);
    }
    const mine = world.texts.filter((text) => text.owner === id);
    const platforms = [...new Set(mine.map((text) => text.platform))];
    return {
      id,
      canonical_name: one.name,
      profession: one.profession,
      affiliation: one.affiliation,
      bio: one.bio,
      relevance: one.relevance,
      homepage: null,
      created_at: "2026-01-09T10:00:00Z",
      aliases: one.accounts.map((account) => ({ alias: account.handle, platform: account.platform })),
      stats: { cards: cardsOf(id).length, appearances: mine.length, sources: platforms.length },
      links: one.accounts.map((account, index) => ({
        id: index + 1,
        url: address(account.platform, `/${account.handle}`),
        kind: account.platform === "website" ? "website" : "social",
        platform: account.platform,
        handle: account.handle,
        confidence: account.status === "confirmed" ? 1 : 0.6,
        match_status: account.status,
        evidence: account.evidence,
      })),
      sources: platforms.map((platform) => {
        const from = mine.filter((text) => text.platform === platform);
        return { id: `${platform}:${id}`, title: from[0]?.title ?? platform, platform, contents: from.length, fetched: from.length, mined: from.length };
      }),
      settled: reviews.persons
        .filter((row) => row.status === "settled")
        .flatMap((row) =>
          row.decisions
            .filter((made) => made.by === "owner" && made.person_id === id && (made.answer === "same" || made.answer === "not-same"))
            .map((made) => ({
              review_id: row.id,
              answer: made.answer as "same" | "not-same",
              what: `${row.mention.role ?? "voice"} “${row.mention.name ?? row.mention.handle ?? ""}” in ${row.examples[0]?.title ?? "a text"}`,
              proof: row.candidates.find((candidate) => candidate.who === id)?.speaks_for.join(", ") ?? "",
              at: made.created_at,
            })),
        ),
    };
  }

  function personCards(id: string) {
    const mine = cardsOf(id);
    const categories: Partial<Record<Category, (PersonCard & PersonCardGap)[]>> = {};
    for (const one of mine) {
      const newest = one.quotes.filter((quote) => speaker(quote) === id && !quote.takenBack).at(-1);
      const { kind, category, subject, claim } = one;
      (categories[category] ??= []).push({
        id: one.id,
        subject,
        claim,
        kind,
        category,
        evidence_level: one.level,
        stats: counts(one),
        support: support(one),
        stance: newest?.stance ?? "supports",
      });
    }
    return { person_id: id, total: mine.length, categories };
  }

  function decide(decision: Decision): { id: number } {
    const key = `${decision.type}:${decision.id}`;
    if (decision.as === "reopen" || (decision.type === "contradiction" && decision.as === "open")) {
      taken.get(key)?.();
      taken.delete(key);
      return { id: decision.id };
    }
    if (taken.has(key)) {
      throw new CommandError("CONFLICT", `question ${decision.id} is already settled`, "open it again first");
    }
    const lists = { person: reviews.persons, contradiction: reviews.contradictions, sample: reviews.samples };
    const list: { id: number }[] = lists[decision.type];
    const at = list.findIndex((row) => row.id === decision.id);
    if (at === -1) {
      throw new CommandError("NOT_FOUND", `question ${decision.id} not found`, "see `fsh review list`");
    }
    const row = list[at];
    reviews.waiting[decision.type] -= 1;
    if (decision.type === "person") {
      const settled = reviews.persons[at];
      if (settled) {
        settled.status = "settled";
        settled.decisions = [
          ...settled.decisions,
          { answer: decision.as as "same", person_id: decision.person, reason: "", quote: null, by: "owner", created_at: `${TODAY}T09:00:00Z` },
        ];
      }
    } else {
      list.splice(at, 1);
    }
    taken.set(key, () => {
      reviews.waiting[decision.type] += 1;
      if (decision.type === "person") {
        const settled = reviews.persons[at];
        if (settled) {
          settled.status = "owner";
          settled.decisions = settled.decisions.filter((made) => made.by === "agent");
        }
      } else if (row) {
        list.splice(at, 0, row);
      }
    });
    return { id: decision.id };
  }

  return {
    helper: () => world.helper,
    stats,
    runs: () => ({ runs: world.runs }),
    audit,
    gaps: () => ({ gaps: world.gaps }),
    improve: () => world.improve,
    search,
    card,
    timeline,
    contradictions: (id) => world.contradictions.filter((row) => row.a === id || row.b === id).map(contradiction),
    people: () => ({
      persons: world.people.map((one) => {
        const mine = world.texts.filter((text) => text.owner === one.id);
        return {
          id: one.id,
          canonical_name: one.name,
          profession: one.profession,
          affiliation: one.affiliation,
          cards: cardsOf(one.id).length,
          appearances: mine.length,
          sources: new Set(mine.map((text) => text.platform)).size,
          questions: reviews.persons.filter((row) => row.status === "owner" && row.candidates.some((candidate) => candidate.who === one.id)).length,
        };
      }),
    }),
    person,
    personCards,
    rulebook: (id) => ({ skills: world.rulebooks[id] ?? [] }),
    graph,
    sites: () => world.sites,
    queue: () => world.queue,
    sessions: () => ({ sessions: world.sessions }),
    reviews: () => structuredClone(reviews),
    decide,
  };
}
