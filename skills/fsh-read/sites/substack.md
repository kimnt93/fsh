---
version: 1
state: draft
find: "https://substack.com/search/{words}"
post:
  address: "https://{writer}.substack.com/p/{post}"
  item: "article"
  text: "div.available-content"
  author: "a[href*='/@']@href"
  time: "div.pencraft"
  link: page
  min: 1
---
Nobody has tried these marks yet; they are guesses.

Every writer has a host of their own: `https://<writer>.substack.com/archive` lists the posts, and each post is stored from its own page. A writer with another domain is not read here. Of a paid post only the free part stands there: store it when it says something by itself. Notes and chats are not read.
