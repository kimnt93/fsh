---
version: 1
state: draft
find: "https://www.linkedin.com/search/results/content/?keywords={words}"
controls: ["…more"]
post:
  address: "https://www.linkedin.com/posts/{post}"
  item: "div[data-urn]"
  text: "div.update-components-text"
  author: "a[href*='/in/']@href"
  time: "span.update-components-actor__sub-description"
  link: page
  min: 1
activity:
  address: ["https://www.linkedin.com/in/{name}/recent-activity/all", "https://www.linkedin.com/company/{name}/posts", "https://www.linkedin.com/search/results/content"]
  item: "div[data-urn]"
  text: "div.update-components-text"
  author: "a[href*='/in/']@href"
  time: "span.update-components-actor__sub-description"
  link: "a[href*='/posts/']@href"
  min: 5
---
Nobody has tried these marks yet; they are guesses.

A person can see that the user has visited their profile. So never open a profile (`/in/<name>`) only to look around: go to the posts by `find`, or open `/in/<name>/recent-activity/all/` when the user has asked for this very person. Steps are few here. A time such as "3d" is stored as it stands, without a day.
