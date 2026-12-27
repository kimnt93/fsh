# The design's one proof: lint, unit tests, build, every state at every width, the handoff check, a clean tree.
# The screenshots run in the pinned Playwright image, so every machine renders the same pixels.
PLUGIN_SKILLS ?= tools/skills
PLAYWRIGHT_IMAGE ?= mcr.microsoft.com/playwright:v1.64.1-noble

# Extra arguments for the container, such as DOCKER_ARGS="--cpus 4" on a computer that others use, and for
# Playwright, such as SHOTS="--project mobile review".
DOCKER_ARGS ?=
SHOTS ?=

.PHONY: verify shots
verify:
	npm run lint
	npm test
	npm run build
	npm run lint:report
	$(MAKE) shots
	python3 $(PLUGIN_SKILLS)/design-handoff/scripts/design_check.py .
	test -z "$$(git status --porcelain)"

shots:
	docker run $(DOCKER_ARGS) --rm --init --ipc=host --user "$$(id -u):$$(id -g)" -e HOME=/tmp -e CI \
	  -v "$(CURDIR):/work" -w /work $(PLAYWRIGHT_IMAGE) npx playwright test $(SHOTS)
