"""The browser of fsh: an installed Chrome on a profile of its own (contract C9; specs/04-sessions-browser.md).

`chrome.py` has the profile folder, who may use it, and the start for the agent; `window.py` has the window in which the user logs in.
Only the commands of the browser import this package; Playwright is loaded when the agent's Chrome starts."""
