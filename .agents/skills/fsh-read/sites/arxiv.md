---
version: 1
state: draft
paper:
  address: "https://arxiv.org/abs/{id}"
  item: "main"
  text: ".mathjax"
  author: "div.authors > a"
  time: "div.dateline"
  link: page
  min: 1
---
A paper is stored from its own page, `/abs/<number>`: its title and its abstract, the first author, and the day on which it was submitted. Lists such as `/list/q-fin/recent` name papers without a day: use them to find numbers, and open the papers. For all the authors and the text of a paper the user has the skill `research-explorer`.
