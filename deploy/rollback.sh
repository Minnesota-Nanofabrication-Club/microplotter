#!/usr/bin/env bash
# Make the newest release other than the live one live again (run on the Pi; used by `make rollback`).
set -euo pipefail
current=$(readlink -f "$HOME/microplotter/current")
previous=""
for dir in $(ls -1dt "$HOME"/microplotter/releases/*/); do
  dir=${dir%/}
  if [ "$dir" != "$current" ]; then previous=$dir; break; fi
done
[ -n "$previous" ] || { echo "No previous release to roll back to." >&2; exit 1; }
SKIP_TESTS=1 exec bash "$previous/deploy/activate-release.sh" "$previous"
