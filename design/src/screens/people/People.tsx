import { useCallback, useState } from "react";
import type { FshApi } from "../../contract/fsh";
import { useLoad } from "../load";
import { PeopleView, type PersonData } from "./PeopleView";

export const ROWS = 50;

export function People({ api, id }: { api: FshApi; id: string | null }) {
  const [filter, setFilter] = useState("");
  const [shown, setShown] = useState(ROWS);
  const people = useLoad(useCallback(async (signal: AbortSignal) => (await api.people(signal)).data.persons, [api]));
  const person = useLoad(
    useCallback(
      async (signal: AbortSignal): Promise<PersonData> => {
        if (id === null) {
          return new Promise<never>(() => undefined);
        }
        const [found, cards, books, around, timeline, reviews] = await Promise.all([
          api.person(id, signal),
          api.personCards(id, signal),
          api.rulebook(id, signal),
          api.graph({ node: `person:${id}`, depth: 1, limit: 500 }, signal),
          api.timeline(`person:${id}`, signal),
          api.reviews(signal),
        ]);
        return {
          person: found.data,
          cards: cards.data,
          rulebooks: books.data.skills,
          around: around.data,
          timeline: timeline.data,
          questions: reviews.data.persons.filter((row) => row.status === "owner" && row.candidates.some((one) => one.who === id)),
        };
      },
      [api, id],
    ),
  );
  return (
    <PeopleView
      people={people.load}
      onRetryPeople={people.retry}
      filter={filter}
      onFilter={(text) => {
        setFilter(text);
        setShown(ROWS);
      }}
      shown={shown}
      onMore={() => setShown(shown + ROWS)}
      id={id}
      person={person.load}
      onRetryPerson={person.retry}
    />
  );
}
