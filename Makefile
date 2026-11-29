# Laptop-side workflow for the Raspberry Pi.
#   make dev          run the web UI locally with the simulator + test camera
#   make test         run the test suite
#   make pi-setup     one-time: configure a freshly flashed Pi (asks for sudo there)
#   make deploy       test, then push HEAD to the Pi; the Pi re-tests, goes live, rolls back on failure
#   make sync         push the working tree as-is (uncommitted too) for quick hardware iteration
#   make rollback     go back to the previous release
#   make logs / ssh / status / open
#
# The Pi account is a shared, generic one (not a personal login). Override with
#   make deploy PI=10.42.0.1   or   PI_USER=someone

PI      ?= microplotter.local
PI_USER ?= plotter
REMOTE  := $(PI_USER)@$(PI)
SSH     := /usr/bin/ssh
PORT    ?= 8000

.PHONY: dev test pi-setup pi-remote deploy sync rollback logs ssh status open hooks

dev:
	uv run microplotter-web --port $(PORT) --camera test --data .dev-data --reload

test:
	uv run pytest -q

hooks:
	git config core.hooksPath scripts/githooks

pi-remote: hooks
	@git remote get-url pi >/dev/null 2>&1 \
	  && git remote set-url pi $(REMOTE):microplotter.git \
	  || git remote add pi $(REMOTE):microplotter.git
	@echo "git remote 'pi' → $$(git remote get-url pi)"

pi-setup: pi-remote
	rsync -a --delete deploy/ $(REMOTE):.microplotter-setup/
	$(SSH) -t $(REMOTE) 'bash ~/.microplotter-setup/pi-setup.sh $(SETUP_ARGS)'

deploy: pi-remote test
	@git diff --quiet HEAD -- || echo "\033[1;33mnote: uncommitted changes are NOT deployed (commit them, or use make sync)\033[0m"
	git push --force --no-verify pi HEAD:refs/heads/main   # tests already ran above

sync: pi-remote
	rsync -a --delete --exclude .git --exclude .venv --exclude .dev-data --exclude '__pycache__' \
	  --exclude 'week11-15' --exclude '_incoming_*' --exclude 'Piezo_RevC_Circuits' --exclude 'docs/book' \
	  ./ $(REMOTE):microplotter/releases/dev/
	$(SSH) $(REMOTE) 'echo "dev-$$(date +%H%M%S)" > ~/microplotter/releases/dev/REVISION && SKIP_TESTS=$${SKIP_TESTS:-1} bash ~/microplotter/releases/dev/deploy/activate-release.sh ~/microplotter/releases/dev'

rollback:
	$(SSH) $(REMOTE) 'cur=$$(readlink -f ~/microplotter/current); prev=$$(ls -1dt ~/microplotter/releases/*/ | while read d; do d=$${d%/}; [ "$$d" != "$$cur" ] && echo "$$d" && break; done); \
	  [ -n "$$prev" ] || { echo "no previous release"; exit 1; }; SKIP_TESTS=1 bash "$$prev/deploy/activate-release.sh" "$$prev"'

logs:
	$(SSH) $(REMOTE) 'journalctl -u microplotter -f -n 50'

status:
	$(SSH) $(REMOTE) 'systemctl --no-pager status microplotter | head -n 12; echo; readlink -f ~/microplotter/current; curl -fsS localhost/api/health; echo'

ssh:
	$(SSH) $(REMOTE)

open:
	xdg-open http://$(PI)/
