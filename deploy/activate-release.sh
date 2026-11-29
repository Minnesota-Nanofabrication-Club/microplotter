#!/usr/bin/env bash
# Makes a release directory the live application on the Pi.
#
#   activate-release.sh <release-dir>
#
# 1. Installs the release's dependencies into its own .venv with uv.
# 2. Runs the test suite, unless SKIP_TESTS=1. A failure leaves the live release unchanged.
# 3. Points ~/microplotter/current at the release and restarts the service.
# 4. Waits for /api/health to report the release's revision. If it does not within
#    30 seconds, switches back to the previous release and exits with an error.
#
# Called by the post-receive hook (make deploy), make sync and rollback.sh.
set -euo pipefail

REL=$(readlink -f "$1")
APP="$HOME/microplotter"
CURRENT="$APP/current"
PORT="${MICROPLOTTER_PORT:-80}"
export PATH="$HOME/.local/bin:$PATH"
# deploy.env (written by pi-setup.sh) may set EXTRAS, e.g. EXTRAS="--extra pi".
[ -f "$APP/deploy.env" ] && . "$APP/deploy.env"

say() { printf '\033[1;34m[pi]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[pi] %s\033[0m\n' "$*" >&2; exit 1; }

cd "$REL"
say "release $(basename "$REL")"

say "installing dependencies"
if [ "${SKIP_TESTS:-0}" = 1 ]; then
  uv sync --frozen --no-dev ${EXTRAS:-} --quiet
else
  uv sync --frozen ${EXTRAS:-} --quiet
  say "running tests"
  uv run --frozen --no-sync pytest -q -x -p no:cacheprovider || die "tests failed; the previous release is still live"
fi

PREV=$(readlink -f "$CURRENT" 2>/dev/null || true)
ln -sfn "$REL" "$CURRENT.new" && mv -T "$CURRENT.new" "$CURRENT"
say "restarting the service"
sudo systemctl restart microplotter

# The release is live once the service answers with this release's revision.
WANT=$(cat "$REL/REVISION" 2>/dev/null || true)
for _ in $(seq 1 30); do
  health=$(curl -fsS "http://localhost:$PORT/api/health" 2>/dev/null || true)
  if [ -n "$health" ] && { [ -z "$WANT" ] || printf '%s' "$health" | grep -q "\"version\":\"$WANT\""; }; then
    say "live: $health"
    # Keep the five newest releases.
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
  die "rolled back to $(basename "$PREV"); this release is not live"
fi
die "service did not come up and there is no previous release to roll back to"
