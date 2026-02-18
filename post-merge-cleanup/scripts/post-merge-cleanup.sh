#!/usr/bin/env bash
set -euo pipefail

branch=$(git branch --show-current)

if [ "$branch" = "main" ]; then
  echo "Already on main — nothing to clean up."
  exit 0
fi

echo "Current branch: $branch"

state=$(gh pr view --json state --jq '.state' 2>&1) || {
  echo "ERROR: No PR found for branch '$branch'."
  exit 1
}

case "$state" in
  MERGED)
    echo "PR state: MERGED"
    ;;
  OPEN)
    echo "ERROR: PR is still open. Not deleting."
    exit 1
    ;;
  CLOSED)
    echo "WARN: PR was closed without merging."
    echo "PROMPT_USER: The PR for '$branch' was closed without merging. Delete the branch anyway?"
    exit 2
    ;;
  *)
    echo "ERROR: Unexpected PR state: $state"
    exit 1
    ;;
esac

git checkout main
git pull
git fetch --prune
git branch -D "$branch"

echo "Done. Deleted '$branch' and switched to main."
