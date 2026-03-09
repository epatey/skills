#!/usr/bin/env python3
"""Fetch GitHub @mentions via the notifications API. Outputs JSON."""

import argparse
import json
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone


def get_github_username() -> str | None:
    """Get the authenticated GitHub username via gh CLI."""
    try:
        result = subprocess.run(
            ["gh", "api", "user", "--jq", ".login"],
            capture_output=True, text=True, timeout=10
        )
        return result.stdout.strip() or None
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None


def get_notifications(since: str, participating: bool = True) -> list[dict]:
    """Fetch notifications from GitHub API."""
    query = (
        f"/notifications?since={since}"
        f"&participating={'true' if participating else 'false'}"
        f"&all=false"
    )
    args = ["gh", "api", query, "--paginate"]
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            return []
        data = json.loads(result.stdout)
        # gh --paginate may return a list or concatenated arrays
        if isinstance(data, list):
            return data
        return [data]
    except (subprocess.TimeoutExpired, FileNotFoundError, json.JSONDecodeError):
        return []


def get_html_url(api_url: str) -> str:
    """Convert a GitHub API URL to an HTML URL via the API."""
    try:
        result = subprocess.run(
            ["gh", "api", api_url, "--jq", ".html_url"],
            capture_output=True, text=True, timeout=10
        )
        return result.stdout.strip() if result.returncode == 0 else api_url
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return api_url


def main():
    parser = argparse.ArgumentParser(description="Fetch GitHub @mentions")
    parser.add_argument(
        "--since-date",
        default=str(date.today() - timedelta(days=1)),
        help="Fetch mentions since this date (YYYY-MM-DD), defaults to yesterday",
    )
    parser.add_argument(
        "--username",
        help="GitHub username (auto-detected if omitted)",
    )
    args = parser.parse_args()

    username = args.username or get_github_username()
    if not username:
        print(json.dumps({"error": "Could not determine GitHub username"}))
        sys.exit(1)

    since_dt = datetime.combine(
        date.fromisoformat(args.since_date),
        datetime.min.time(),
        tzinfo=timezone.utc,
    )
    since_iso = since_dt.isoformat()

    notifications = get_notifications(since_iso)

    # Filter to mention-related reasons
    mention_reasons = {"mention", "review_requested", "assign", "team_mention"}
    mentions = [
        n for n in notifications
        if n.get("reason") in mention_reasons
    ]

    results = []
    for n in mentions:
        subject = n.get("subject", {})
        repo = n.get("repository", {})
        api_url = subject.get("url", "")
        html_url = get_html_url(api_url) if api_url else ""

        results.append({
            "title": subject.get("title", ""),
            "type": subject.get("type", ""),
            "reason": n.get("reason", ""),
            "repo_full_name": repo.get("full_name", ""),
            "repo_name": repo.get("name", ""),
            "url": html_url,
            "updated_at": n.get("updated_at", ""),
        })

    output = {
        "since": args.since_date,
        "username": username,
        "total_mentions": len(results),
        "results": results,
    }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
