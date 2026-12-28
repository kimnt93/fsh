---
version: 1
state: tested
tested_on: 2026-12-28
thread:
  address: "https://news.ycombinator.com/item?id={id}"
  item: "tr.comtr"
  text: "div.commtext"
  author: "span.comhead > a"
  time: "span.age@title"
  link: "span.age > a@href"
  min: 1
---
What is stored are the comments of one page, `/item?id=<number>`: each has its author, its moment and an address of its own. On the front page and the other lists a title and its author stand in two rows, so nothing is stored from there: use them to find the numbers of the discussions.
