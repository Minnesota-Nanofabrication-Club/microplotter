# Development and deployment commands. Run `make help` for the list.
#
# Targets that talk to the Raspberry Pi use SSH as $(PI_USER)@$(PI). Unless PI
# is given (`make deploy PI=10.0.0.5`), the first of microplotter.local
# (Ethernet, local Wi-Fi) and PI_FALLBACK (the Pi's campus-network address)
# that accepts SSH is used; the check runs once, only for targets that need it.

PI_USER     ?= plotter
PI_FALLBACK ?= 10.133.217.21
PORT        ?= 8000
SSH         := /usr/bin/ssh
ifeq ($(origin PI),undefined)
PI = $(eval PI := $(shell scripts/pi-address.sh microplotter.local $(PI_FALLBACK)))$(PI)
endif
REMOTE = $(PI_USER)@$(PI)

.DEFAULT_GOAL := help
.PHONY: help dev test docs hooks pi-remote pi-setup deploy sync rollback status logs ssh open

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  \033[1m%-10s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

dev: ## Run the web interface locally on PORT (8000) with the test-pattern camera; reloads on code changes
	uv run microplotter-web --port $(PORT) --camera test --data .dev-data --debug

test: ## Run the test suite
	uv run pytest -q

docs: ## Build the documentation site into docs/book and serve it at http://localhost:3000
	mdbook serve docs --open

hooks: ## Use the repository's git hooks (runs the tests before every push to the Pi)
	@git config core.hooksPath scripts/githooks

pi-remote: hooks ## Point the git remote "pi" at the Pi
	@echo "Pi: $(REMOTE)"
	@git remote get-url pi >/dev/null 2>&1 \
	  && git remote set-url pi $(REMOTE):microplotter.git \
	  || git remote add pi $(REMOTE):microplotter.git

pi-setup: pi-remote ## One-time setup of a freshly flashed Pi (asks for the Pi's sudo password); SETUP_ARGS are passed on
	rsync -a --delete deploy/ $(REMOTE):.microplotter-setup/
	$(SSH) -t $(REMOTE) 'bash ~/.microplotter-setup/pi-setup.sh $(SETUP_ARGS)'

deploy: pi-remote test ## Test, then push the committed HEAD to the Pi, which tests it again and makes it live
	@git diff --quiet HEAD -- || printf '\033[1;33mUncommitted changes are not deployed (commit them, or use make sync).\033[0m\n'
	git push --force --no-verify pi HEAD:refs/heads/main

sync: pi-remote ## Copy the working tree to the Pi as-is (uncommitted changes included) and make it live
	rsync -a --delete --exclude-from=deploy/sync-exclude ./ $(REMOTE):microplotter/releases/dev/
	$(SSH) $(REMOTE) 'echo "dev-$$(date +%H%M%S)" > ~/microplotter/releases/dev/REVISION && SKIP_TESTS=$${SKIP_TESTS:-1} bash ~/microplotter/releases/dev/deploy/activate-release.sh ~/microplotter/releases/dev'

rollback: ## Make the previous release live again
	$(SSH) $(REMOTE) 'bash ~/microplotter/current/deploy/rollback.sh'

status: ## Show the service status and the live release on the Pi
	$(SSH) $(REMOTE) 'systemctl --no-pager status microplotter | head -n 12; echo; readlink -f ~/microplotter/current; curl -fsS localhost/api/health; echo'

logs: ## Follow the web service's log on the Pi
	$(SSH) $(REMOTE) 'journalctl -u microplotter -f -n 50'

ssh: ## Open a shell on the Pi
	$(SSH) $(REMOTE)

open: ## Open the web interface on the Pi in the browser
	xdg-open http://$(PI)/
