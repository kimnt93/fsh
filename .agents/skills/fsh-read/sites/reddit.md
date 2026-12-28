---
version: 1
state: draft
find: "https://www.reddit.com/search/?q={words}"
thread:
  address: "https://www.reddit.com/r/{name}/comments/{id}/{title}"
  item: "[permalink]"
  text: "div.md"
  author: "a[href^='/user/']@href"
  time: "time@datetime"
  link: "@permalink"
  min: 1
list:
  address: ["https://www.reddit.com/r/{name}", "https://www.reddit.com/r/{name}/new", "https://www.reddit.com/r/{name}/top", "https://www.reddit.com/user/{name}/submitted"]
  item: "shreddit-post"
  text: "a[slot]"
  author: "a[href^='/user/']@href"
  time: "@created-timestamp"
  link: "@permalink"
  min: 5
---
Nobody has tried these marks yet; they are guesses.

A list of `/r/<name>/new` shows titles and the beginning of a text. Open the threads that fit: there the post and its answers stand in full, and each answer is a post of its own. "View more comments" loads more of them. A title that begins with a word such as `buy` or `vote` makes an address that fsh refuses: such a post is not stored.
