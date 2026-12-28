import { Command, Screen, Stack, Text } from "../../primitives";

/** Why the server does not answer this page: it never got a key, or the link that brought it had been used. */
export type LockedWhy = "no-key" | "used-link";

const SAID: Record<LockedWhy, { title: string; text: string }> = {
  "no-key": {
    title: "This page has no key",
    text: "The dashboard answers only the browser that has opened its link, and a new start of the dashboard has a new link.",
  },
  "used-link": {
    title: "This link was used already",
    text: "A link opens the page in one browser, once. A newer one ends it, too.",
  },
};

/** What stands in the place of every screen until the page has a key. */
export function Locked({ why }: { why: LockedWhy }) {
  const { title, text } = SAID[why];
  return (
    <Screen title={title} lead={text}>
      <Stack gap={3} align="start">
        <Text>In the terminal where the dashboard runs, press Enter: it shows a new link. Open that one here. When it does not run any more, start it again:</Text>
        <Command>fsh dashboard</Command>
      </Stack>
    </Screen>
  );
}
