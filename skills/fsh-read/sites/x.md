---
version: 1
state: draft
open: ["https://x.com/{name}", "https://x.com/{name}/status/{id}"]
find: "https://x.com/search?q={words}&f=live"
thread:
  address: "https://x.com/{name}/status/{id}"
  item: "article"
  text: "div[lang]"
  author: "a:has(time)@href"
  time: "time@datetime"
  link: "a:has(time)@href"
  min: 1
timeline:
  address: ["https://x.com/{name}", "https://x.com/{name}/with_replies", "https://x.com/search?q={words}"]
  item: "article"
  text: "div[lang]"
  author: "a:has(time)@href"
  time: "time@datetime"
  link: "a:has(time)@href"
  min: 5
---
Nobody has tried these marks yet; they are guesses.

Begin with the page of an author or with `find`. A list keeps only the posts around the screen: store what you see before you scroll. An advertisement has no time and is never stored. A post that another one quotes is not part of it: open the quoted one to store it. A long post ends with "Show more": open the post itself for all of it. The page `home` is the reader's own list: leave it alone.
