---
version: 1
state: draft
find: "https://www.facebook.com/search/posts/?q={words}"
post:
  address: ["https://www.facebook.com/{name}/posts/{post}", "https://www.facebook.com/groups/{group}/posts/{post}"]
  item: "div[role='article']:has(h3)"
  text: "div[data-ad-preview]"
  author: "h3 a"
  time: "a[href*='/posts/']"
  link: page
  min: 1
timeline:
  address: ["https://www.facebook.com/{name}", "https://www.facebook.com/groups/{group}"]
  item: "div[role='article']:has(h3)"
  text: "div[data-ad-preview]"
  author: "h3 a"
  time: "a[href*='/posts/']"
  link: "a[href*='/posts/']@href"
  min: 5
---
Nobody has tried these marks yet; they are guesses.

Read only public pages and groups that the user has named. A page shows its first posts and then no more: the rest loads through one address that also changes things, and fsh keeps it closed. So do not scroll for more; open the posts that you see. "See more" shows the whole text of a post. A time such as "3d" is stored as it stands, without a day.
