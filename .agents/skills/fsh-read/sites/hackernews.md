---
version: 1
state: draft
thread:
  address: "https://news.ycombinator.com/item?id={id}"
  item: "tr.comtr"
  text: "div.commtext"
  author: "a.hnuser"
  time: "span.age@title"
  link: "span.age > a@href"
  min: 5
---
What is stored are the comments of one page, `/item?id=<number>`: each has its author, its moment and an address of its own. On the front page and the other lists a title and its author stand in two rows, so nothing is stored from there: use them to find the numbers of the discussions.
