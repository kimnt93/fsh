---
version: 1
state: draft
find: "https://www.youtube.com/results?search_query={words}"
controls: ["...more"]
search:
  address: "https://www.youtube.com/results?search_query={words}"
  item: "ytd-video-renderer"
  text: "h3"
  author: "ytd-channel-name a[href^='/@']@href"
  time: "span.inline-metadata-item"
  link: "a[href^='/watch']@href"
  min: 5
video:
  address: "https://www.youtube.com/watch?v={id}"
  item: "ytd-watch-metadata"
  text: "ytd-text-inline-expander"
  author: "ytd-channel-name a[href^='/@']@href"
  time: "ytd-watch-info-text span"
  link: page
  min: 1
---
Nobody has tried these marks yet; they are guesses.

Begin with `find`, then open the videos that fit. On a video press "...more" once: it unfolds the description, and that is the text that is stored, not what is spoken. A list of the videos of a channel names no author at each video, so nothing is stored from it: open the videos themselves. When a page shows no list, its request was stopped, and only the user can allow it: go on with a video, or end with `not_readable`.

For the user, once `fsh site steps youtube` has shown exactly these three under `stopped`:

fsh site allow youtube POST https://www.youtube.com/youtubei/v1/browse
fsh site allow youtube POST https://www.youtube.com/youtubei/v1/next
fsh site allow youtube POST https://www.youtube.com/youtubei/v1/search
