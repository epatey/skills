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


def get_commits(repo: Path, since: str, until: str, author_email: str) -> list[dict]:
    """Get commits from a repo for a single day."""
    try:
        result = subprocess.run(
            [
                "git", "log",
                f"--since={since}",
                f"--until={until}",
                f"--author={author_email}",
                "--all",
                "--format=%H|||%s|||%ai|||%D",
            ],
            cwd=repo, capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0 or not result.stdout.strip():
            return []

        commits = []
        for line in result.stdout.strip().split("\n"):
            parts = line.split("|||")
            if len(parts) >= 3:
                commits.append({
                    "hash": parts[0],
                    "message": parts[1],
                    "date": parts[2],
                    "refs": parts[3] if len(parts) > 3 else "",
                })
        return commits
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return []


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
    next_day = str(scan_date + timedelta(days=1))

    results = []
    for repo in repos:
        commits = get_commits(repo, args.date, next_day, author_email)
        if not commits:
            continue

        repo_info = {
            "repo": repo.name,
            "repo_path": str(repo),
            "commits": commits,
            "top_level_dirs": detect_monorepo_paths(repo, commits),
        }

        if args.include_diffs:
            for commit in commits:
                commit["diff_summary"] = get_diff_summary(repo, commit["hash"])

        results.append(repo_info)

    output = {
        "scan_date": args.date,
        "author_email": author_email,
        "repos_scanned": len(repos),
        "repos_with_commits": len(results),
        "results": results,
    }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
