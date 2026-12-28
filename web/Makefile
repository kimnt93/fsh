# The checks of the page. `verify` has everything on invented data: lint, unit tests, the built page, every state at every
# width as it was accepted, the handoff check, a clean tree. `live` opens the built page on the real commands.
# The browsers run in the pinned Playwright image, so every machine renders the same pixels.
PLUGIN_SKILLS ?= tools/skills
PLAYWRIGHT_IMAGE ?= mcr.microsoft.com/playwright:v1.64.1-noble

# Extra arguments for the container, such as DOCKER_ARGS="--cpus 4" on a computer that others use, and for
# Playwright, such as SHOTS="--project mobile review".
DOCKER_ARGS ?=
SHOTS ?=
IN_IMAGE = docker run $(DOCKER_ARGS) --rm --init --ipc=host --user "$$(id -u):$$(id -g)" -e HOME=/tmp -e CI \
  -v "$(CURDIR):/work" -w /work

.PHONY: verify build shots look live
# `npm run build` makes dist/ again, so a page that does not belong to its sources is a change in the tree, and red.
verify:
	npm run lint
	npm test
	npm run build
	npm run lint:report
	$(MAKE) look
	python3 $(PLUGIN_SKILLS)/design-handoff/scripts/design_check.py .
	test -z "$$(git status --porcelain)" || { git status --short; exit 1; }

build:
	npm ci --ignore-scripts
	npm run build

shots:
	$(IN_IMAGE) $(PLAYWRIGHT_IMAGE) npx playwright test $(SHOTS)

# Every picture anew, each compared with look.json.
look:
	rm -rf shots .design/shots
	$(MAKE) shots SHOTS=
	node e2e/look.mjs

# The dashboard runs on this computer, on an invented store in a temporary folder; the browsers in the image share its
# network, because the server answers at 127.0.0.1 only.
live:
	cd .. && uv run --frozen python -m tests.dashboard.live --image "$(PLAYWRIGHT_IMAGE)"
