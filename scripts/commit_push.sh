#!/usr/bin/env bash
# commit_push.sh MESSAGE PATH...
# Commit the named paths and push to main, rebasing on top of anything pushed meanwhile.
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "usage: commit_push.sh MESSAGE PATH..." >&2
  exit 2
fi
message="$1"
shift

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

for path in "$@"; do
  if [ -e "$path" ]; then
    git add -- "$path"
  fi
done

if git diff --cached --quiet; then
  echo "Nothing to commit."
  exit 0
fi
git commit --quiet -m "$message"

delay=3
for attempt in 1 2 3 4 5; do
  if git pull --rebase --autostash origin main; then
    if git push origin HEAD:main; then
      echo "Pushed on attempt $attempt."
      exit 0
    fi
  else
    git_dir="$(git rev-parse --git-dir)"
    if [ -d "$git_dir/rebase-merge" ] || [ -d "$git_dir/rebase-apply" ]; then
      git rebase --abort
      echo "Rebase conflict; not pushing." >&2
      exit 1
    fi
  fi
  if [ "$attempt" -lt 5 ]; then
    sleep "$delay"
    delay=$((delay * 2))
  fi
done

echo "Could not push after 5 attempts." >&2
exit 1
