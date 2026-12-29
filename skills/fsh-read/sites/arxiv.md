---
version: 1
state: tested
tested_on: 2026-12-28
paper:
  address: "https://arxiv.org/abs/{id}"
  item: "main"
  text: ".mathjax"
  author: "div.authors > a"
  time: "div.dateline"
  link: page
  min: 1
---
A paper is stored from its own page, `/abs/<number>`: its title and its abstract, the first author, and the day on which it was submitted. Lists such as `/list/q-fin/recent` name papers without a day: use them to find numbers, and open the papers. For all the authors and the text of a paper the user has `fsh read openalex` and `fsh read document`.
