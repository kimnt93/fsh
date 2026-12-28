import type { ReactNode } from "react";
import type { Support } from "../contract/fsh";
import { Balance, Notice, Screen, Skeleton, Stack, Text, TextLink, type ScreenProps } from "../primitives";
import { capital, people } from "./format";
import type { Load, Problem } from "./load";
import { paths } from "./paths";

// Pieces that more than one screen shows.

/** What went wrong, in the words of the command, and what to do about it. */
export function ProblemNotice({ what, problem, onRetry }: { what: string; problem: Problem; onRetry: () => void }) {
  return (
    <Notice tone="danger" title={`${what} did not load`} action={problem.retry ? { label: "Try again", onPress: onRetry } : undefined}>
      <Text>{`${capital(problem.message)}.`}</Text>
      {problem.hint ? <Text>{`What helps: ${problem.hint}.`}</Text> : null}
    </Notice>
  );
}

export function SlowNote() {
  return (
    <Text tone="muted" announce>
      Still working. The first answer after a start takes longer.
    </Text>
  );
}

export interface LoadedProps<T> {
  /** "The card", as the start of a sentence. */
  what: string;
  load: Load<T>;
  onRetry: () => void;
  rows?: number;
  children: (data: T) => ReactNode;
}

/** The content when it is there; until then its shape, or what went wrong. */
export function Loaded<T>({ what, load, onRetry, rows = 6, children }: LoadedProps<T>) {
  if (load.status === "ready") {
    return children(load.data);
  }
  if (load.status === "error") {
    return <ProblemNotice what={what} problem={load.problem} onRetry={onRetry} />;
  }
  return (
    <Stack gap={4}>
      {load.slow ? <SlowNote /> : null}
      <Skeleton label={`${what} is loading`} rows={rows} />
    </Stack>
  );
}

/** A screen whose title is the same before and after loading. */
export function LoadedScreen<T>({ screen, ...rest }: LoadedProps<T> & { screen: Omit<ScreenProps, "children"> }) {
  return (
    <Screen {...screen}>
      <Loaded {...rest} />
    </Screen>
  );
}

/** The support of a card in one line: the number, its scale, and the people behind it. */
export function SupportLine({ support }: { support: Support }) {
  return (
    <Stack direction="row" gap={3} align="center" wrap>
      <Balance value={support.value} />
      <Text variant="small" tone="muted">
        {people(support)}
      </Text>
    </Stack>
  );
}

export function WhoLink({ person }: { person: { id: string | null; name: string | null; handle?: string | null } }) {
  if (person.id !== null) {
    return <TextLink to={paths.person(person.id)} label={person.name ?? person.id} weight="bold" />;
  }
  return <Text weight="bold">{person.handle ?? person.name ?? "Unknown voice"}</Text>;
}
