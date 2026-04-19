#!/usr/bin/env python3
"""Scan git repos for today's commits by the current user. Outputs JSON."""

import argparse
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path


def find_git_repos(base_dir: Path, max_depth: int = 2) -> list[Path]:
    """Find directories containing .git, up to max_depth levels deep."""
    repos = []
    for root, dirs, _ in os.walk(base_dir):
        depth = len(Path(root).relative_to(base_dir).parts)
        if depth > max_depth:
            dirs.clear()
            continue
        if ".git" in dirs:
            repos.append(Path(root))
            dirs.remove(".git")
    return repos


def get_user_email(repo: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "config", "user.email"],
            cwd=repo, capture_output=True, text=True, timeout=5
        )
        return result.stdout.strip() or None
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None


def get_default_branch(repo: Path) -> str | None:
    """Find the default branch (main or master)."""
    for name in ("main", "master"):
        result = subprocess.run(
            ["git", "rev-parse", "--verify", name],
            cwd=repo, capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            return name
    return None


def get_local_branches(repo: Path) -> list[str]:
    """Return local branch names."""
    try:
        result = subprocess.run(
            ["git", "branch", "--format=%(refname:short)"],
            cwd=repo, capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0 or not result.stdout.strip():
            return []
        return [b.strip() for b in result.stdout.strip().split("\n") if b.strip()]
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return []


def get_commits(repo: Path, since: str, until: str, author_email: str) -> list[dict]:
    """Get the user's commits from feature branches (merge-base..branch) for a single day."""
    default_branch = get_default_branch(repo)
    branches = get_local_branches(repo)

    all_commits = []
    seen_hashes: set[str] = set()

    for branch in branches:
        is_default = branch == default_branch

        if is_default:
            # On the default branch, only get direct commits (not merged-in work)
            log_range = [default_branch, "--first-parent"]
        elif default_branch:
            # Feature branch: only commits between merge-base and tip
            log_range = [f"{default_branch}..{branch}"]
        else:
            # No default branch found — just scan the branch directly
            log_range = [branch]

        try:
            result = subprocess.run(
                [
                    "git", "log",
                    *log_range,
                    f"--since={since}",
                    f"--until={until}",
                    f"--author={author_email}",
                    "--format=%H|||%s|||%ai|||%D",
                ],
                cwd=repo, capture_output=True, text=True, timeout=10
            )
            if result.returncode != 0 or not result.stdout.strip():
                continue

            for line in result.stdout.strip().split("\n"):
                parts = line.split("|||")
                if len(parts) >= 3 and parts[0] not in seen_hashes:
                    seen_hashes.add(parts[0])
                    all_commits.append({
                        "hash": parts[0],
                        "message": parts[1],
                        "date": parts[2],
                        "refs": parts[3] if len(parts) > 3 else "",
                        "branch": branch,
                        "branch_type": "main" if is_default else "feature",
                    })
        except (subprocess.TimeoutExpired, FileNotFoundError):
            continue

    return all_commits


def get_diff_stats(repo: Path, commit_hash: str) -> dict:
    """Get diffstat for a commit."""
    try:
        result = subprocess.run(
            ["git", "diff-tree", "--no-commit-id", "-r", "--stat", commit_hash],
            cwd=repo, capture_output=True, text=True, timeout=10
        )
        return {"stat": result.stdout.strip()}
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return {"stat": ""}


def get_diff_summary(repo: Path, commit_hash: str) -> str:
    """Get abbreviated diff for a commit (first 200 lines)."""
    try:
        result = subprocess.run(
            ["git", "show", "--stat", "--format=%B", commit_hash],
            cwd=repo, capture_output=True, text=True, timeout=10
        )
        lines = result.stdout.strip().split("\n")
        return "\n".join(lines[:200])
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return ""


def detect_monorepo_paths(repo: Path, commits: list[dict]) -> list[str]:
    """For each commit, find which top-level directories were touched."""
    paths = set()
    for commit in commits:
        try:
            result = subprocess.run(
                ["git", "diff-tree", "--no-commit-id", "-r", "--name-only", commit["hash"]],
                cwd=repo, capture_output=True, text=True, timeout=10
            )
            for line in result.stdout.strip().split("\n"):
                if "/" in line:
                    paths.add(line.split("/")[0])
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass
    return sorted(paths)


def find_submodules(repo: Path) -> list[tuple[str, Path]]:
    """Return (submodule_name, submodule_path) for each submodule in a repo."""
    try:
        result = subprocess.run(
            ["git", "submodule", "status"],
            cwd=repo, capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0 or not result.stdout.strip():
            return []
        submodules = []
        for line in result.stdout.strip().split("\n"):
            # Format: " <hash> <path> (<ref>)" or "-<hash> <path>" (uninitialized)
            parts = line.strip().lstrip("-+").split()
            if len(parts) >= 2:
                sub_path = repo / parts[1]
                sub_name = Path(parts[1]).name
                if sub_path.is_dir():
                    submodules.append((sub_name, sub_path))
        return submodules
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return []


def main():
    parser = argparse.ArgumentParser(description="Scan git repos for today's commits")
    parser.add_argument("--base-dir", default=str(Path.home() / "code"),
                        help="Base directory to scan for repos")
    parser.add_argument("--date", default=str(date.today()),
                        help="Date to scan (YYYY-MM-DD), defaults to today")
    parser.add_argument("--include-diffs", action="store_true",
                        help="Include diff summaries (slower)")
    args = parser.parse_args()

    base = Path(args.base_dir)
    if not base.is_dir():
        print(json.dumps({"error": f"{base} is not a directory"}))
        sys.exit(1)

    repos = find_git_repos(base)
    # Determine author email from the first repo that has one configured
    author_email = None
    for repo in repos:
        author_email = get_user_email(repo)
        if author_email:
            break

    if not author_email:
        print(json.dumps({"error": "Could not determine git user.email"}))
        sys.exit(1)

    scan_date = date.fromisoformat(args.date)
    # Git interprets bare dates (YYYY-MM-DD) as "current time on that date",
    # not midnight. Append T00:00:00 so --since covers the full day.
    since = f"{scan_date}T00:00:00"
    until = f"{scan_date + timedelta(days=1)}T00:00:00"

    # Collect all (name, path) pairs: top-level repos + their submodules
    scan_targets: list[tuple[str, Path]] = [(r.name, r) for r in repos]
    for repo in repos:
        for sub_name, sub_path in find_submodules(repo):
            scan_targets.append((sub_name, sub_path))

    # Deduplicate commits across repos/submodules by hash
    seen_hashes: set[str] = set()
    results = []

    for repo_name, repo_path in scan_targets:
        commits = get_commits(repo_path, since, until, author_email)
        if not commits:
            continue

        # Skip commits already seen from another mount of the same repo
        unique_commits = [c for c in commits if c["hash"] not in seen_hashes]
        seen_hashes.update(c["hash"] for c in unique_commits)
        if not unique_commits:
            continue

        repo_info = {
            "repo": repo_name,
            "repo_path": str(repo_path),
            "commits": unique_commits,
            "top_level_dirs": detect_monorepo_paths(repo_path, unique_commits),
        }

        if args.include_diffs:
            for commit in unique_commits:
                commit["diff_summary"] = get_diff_summary(repo_path, commit["hash"])

        results.append(repo_info)

    output = {
        "scan_date": args.date,
        "author_email": author_email,
        "repos_scanned": len(scan_targets),
        "repos_with_commits": len(results),
        "results": results,
    }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
