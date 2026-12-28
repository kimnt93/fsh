---
version: 1
state: tested
tested_on: 2026-12-28
timeline:
  address: "https://bsky.app/profile/{name}"
  item: "div[role='link']:has(a[href*='/post/'])"
  text: "div[data-word-wrap]"
  author: "a[href*='/post/']@href"
  time: "a[href*='/post/']@aria-label"
  link: "a[href*='/post/']@href"
  min: 5
---
The page of an author, `/profile/<name>`, shows their posts without a login; some authors allow that only with one, and then there is nothing to read. The author of a post that was passed on is the one who wrote it. A picture without words is no post for fsh.
