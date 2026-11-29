#!/usr/bin/env bash
# Runs ON THE PI. Make a release directory the live app, or roll back.
#
#   activate-release.sh <release-dir>
#
# 1. uv sync the release's own .venv (Python + deps; cached, so fast after the first time)
# 2. run the test suite on the Pi (skip with SKIP_TESTS=1)
# 3. point ~/microplotter/current at it and restart the service
# 4. health-check http://localhost/api/health; on failure switch back to the
#    previous release and exit non-zero, so a bad push never leaves the
#    machine without a working UI
#
# Called by the git post-receive hook (`make deploy`) and by `make sync`.
set -euo pipefail

REL=$(readlink -f "$1")
APP="$HOME/microplotter"
CURRENT="$APP/current"
PORT="${MICROPLOTTER_PORT:-80}"
export PATH="$HOME/.local/bin:$PATH"
[ -f "$APP/deploy.env" ] && . "$APP/deploy.env"   # EXTRAS="--extra pi" etc.

say() { printf '\033[1;34m[pi]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[pi] %s\033[0m\n' "$*" >&2; exit 1; }

cd "$REL"
say "release $(basename "$REL")"

say "installing dependencies…"
if [ "${SKIP_TESTS:-0}" = 1 ]; then
  uv sync --frozen --no-dev ${EXTRAS:-} --quiet
else
  uv sync --frozen ${EXTRAS:-} --quiet
  say "running tests on the Pi…"
  uv run --frozen --no-sync pytest -q -x -p no:cacheprovider || die "tests failed on the Pi — NOT deployed, the previous release is still live"
fi

PREV=$(readlink -f "$CURRENT" 2>/dev/null || true)
ln -sfn "$REL" "$CURRENT.new" && mv -T "$CURRENT.new" "$CURRENT"
say "restarting service…"
sudo systemctl restart microplotter

# Healthy = answering AND reporting this release's revision (not a stale process).
WANT=$(cat "$REL/REVISION" 2>/dev/null || true)
for _ in $(seq 1 30); do
  health=$(curl -fsS "http://localhost:$PORT/api/health" 2>/dev/null || true)
  if [ -n "$health" ] && { [ -z "$WANT" ] || printf '%s' "$health" | grep -q "\"version\":\"$WANT\""; }; then
    say "live: $health"
    # keep the five newest releases (plus whatever is live)
    ls -1dt "$APP"/releases/*/ 2>/dev/null | tail -n +6 | while read -r old; do
      [ "$(readlink -f "$old")" = "$REL" ] || rm -rf "$old"
    done
    exit 0
  fi
  sleep 1
done

say "health check failed; last log lines:"
journalctl -u microplotter -n 25 --no-pager || true
if [ -n "$PREV" ] && [ "$PREV" != "$REL" ]; then
  ln -sfn "$PREV" "$CURRENT.new" && mv -T "$CURRENT.new" "$CURRENT"
  sudo systemctl restart microplotter
  for _ in $(seq 1 20); do curl -fsS "http://localhost:$PORT/api/health" >/dev/null 2>&1 && break; sleep 1; done
  die "rolled back to $(basename "$PREV") — this push is NOT live"
fi
die "service did not come up and there is no previous release to roll back to"
