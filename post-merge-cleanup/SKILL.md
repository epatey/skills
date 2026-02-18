---
name: post-merge-cleanup
description: Clean up local git branch after a PR is merged. Checks out main, pulls latest, prunes stale remote-tracking branches, and safely deletes the old branch. Verifies PR merge status via GitHub CLI to safely handle squash merges. Use when user says "clean up", "post-merge cleanup", or wants to switch back to main after a PR merge.
disable-model-invocation: true
---

# Post-Merge Cleanup

Run the bundled script:

```bash
bash "$SKILL_DIR/scripts/post-merge-cleanup.sh"
```

## Handling the result

- **Exit 0** — success. Report what was done.
- **Exit 1** — error (PR still open, no PR found, etc.). Report the error message from stdout.
- **Exit 2** — the PR was closed without merging. Ask the user if they want to delete the branch anyway. If yes, run:
  ```bash
  branch=$(git branch --show-current)
  git checkout main && git pull && git fetch --prune && git branch -D "$branch"
  ```
