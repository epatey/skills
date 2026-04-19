#!/usr/bin/env python3
"""Fetch GitHub @mentions via the notifications API. Outputs JSON.

Verifies each notification against the actual PR/issue timeline to ensure
the @mention or review request genuinely occurred within the scan window,
filtering out stale threads that merely got updated.
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone


def gh_api(endpoint: str, timeout: int = 15) -> dict | list | None:
    """Call gh api and return parsed JSON, or None on failure."""
    try:
        result = subprocess.run(
            ["gh", "api", endpoint],
            capture_output=True, text=True, timeout=timeout,
        )
        if result.returncode != 0:
            return None
        return json.loads(result.stdout)
    except (subprocess.TimeoutExpired, FileNotFoundError, json.JSONDecodeError):
        return None


def gh_api_paginated(endpoint: str, timeout: int = 30) -> list:
    """Call gh api --paginate and return a flat list."""
    try:
        result = subprocess.run(
            ["gh", "api", endpoint, "--paginate"],
            capture_output=True, text=True, timeout=timeout,
        )
        if result.returncode != 0:
            return []
        data = json.loads(result.stdout)
        return data if isinstance(data, list) else [data]
    except (subprocess.TimeoutExpired, FileNotFoundError, json.JSONDecodeError):
        return []


def get_github_username() -> str | None:
    """Get the authenticated GitHub username via gh CLI."""
    data = gh_api("user")
    return data.get("login") if isinstance(data, dict) else None


def get_html_url(api_url: str) -> str:
    """Convert a GitHub API URL to an HTML URL via the API."""
    data = gh_api(api_url)
    return data.get("html_url", api_url) if isinstance(data, dict) else api_url


def _extract_repo_and_number(subject_url: str) -> tuple[str, str] | None:
    """Extract 'owner/repo' and issue/PR number from a subject API URL."""
    m = re.search(r"repos/([^/]+/[^/]+)/(issues|pulls)/(\d+)", subject_url)
    return (m.group(1), m.group(3)) if m else None


def verify_mention_date(
    subject_url: str,
    reason: str,
    username: str,
    since: datetime,
) -> datetime | None:
    """Check PR/issue for actual @mention or review request within the window.

    Returns the datetime of the qualifying event, or None if stale.
    """
    parsed = _extract_repo_and_number(subject_url)
    if not parsed:
        return None
    repo_full, number = parsed

    if reason == "review_requested":
        result = _check_review_requested(repo_full, number, username, since)
        # If the review request itself is stale, still surface if there are new comments
        return result or _check_new_comments(repo_full, number, username, since)
    elif reason == "mention":
        return _check_mention_in_comments(repo_full, number, username, since)
    elif reason == "assign":
        return _check_assignment(repo_full, number, username, since)
    elif reason in ("comment", "author"):
        return _check_new_comments(repo_full, number, username, since)
    else:
        # team_mention — hard to verify precisely, trust the notification
        return since


def _check_review_requested(
    repo: str, number: str, username: str, since: datetime,
) -> datetime | None:
    """Look for review_requested timeline events targeting the user."""
    events = gh_api_paginated(f"/repos/{repo}/issues/{number}/timeline")
    for e in events:
        if e.get("event") != "review_requested":
            continue
        requested = e.get("requested_reviewer", {})
        if requested.get("login", "").lower() != username.lower():
            continue
        created = e.get("created_at")
        if created and datetime.fromisoformat(created) >= since:
            return datetime.fromisoformat(created)
    return None


def _check_mention_in_comments(
    repo: str, number: str, username: str, since: datetime,
) -> datetime | None:
    """Look for @username in comments created since the window."""
    since_iso = since.isoformat()
    pattern = re.compile(rf"@{re.escape(username)}\b", re.IGNORECASE)

    # Check issue/PR body
    item = gh_api(f"/repos/{repo}/issues/{number}")
    if isinstance(item, dict):
        body = item.get("body") or ""
        created = item.get("created_at")
        if pattern.search(body) and created:
            if datetime.fromisoformat(created) >= since:
                return datetime.fromisoformat(created)

    # Check issue comments (includes PR conversation comments)
    comments = gh_api_paginated(
        f"/repos/{repo}/issues/{number}/comments?since={since_iso}"
    )
    for c in comments:
        body = c.get("body") or ""
        created = c.get("created_at")
        if pattern.search(body) and created:
            dt = datetime.fromisoformat(created)
            if dt >= since:
                return dt

    # Check PR review comments (inline code comments)
    review_comments = gh_api_paginated(
        f"/repos/{repo}/pulls/{number}/comments?since={since_iso}"
    )
    for c in review_comments:
        body = c.get("body") or ""
        created = c.get("created_at")
        if pattern.search(body) and created:
            dt = datetime.fromisoformat(created)
            if dt >= since:
                return dt

    return None


def _check_new_comments(
    repo: str, number: str, username: str, since: datetime,
) -> datetime | None:
    """Check if there are new comments by others on a PR/issue the user authored."""
    since_iso = since.isoformat()
    comments = gh_api_paginated(
        f"/repos/{repo}/issues/{number}/comments?since={since_iso}"
    )
    for c in comments:
        # Skip the user's own comments
        author = c.get("user", {}).get("login", "")
        if author.lower() == username.lower():
            continue
        created = c.get("created_at")
        if created:
            dt = datetime.fromisoformat(created)
            if dt >= since:
                return dt

    # Also check PR review comments (inline code comments)
    review_comments = gh_api_paginated(
        f"/repos/{repo}/pulls/{number}/comments?since={since_iso}"
    )
    for c in review_comments:
        author = c.get("user", {}).get("login", "")
        if author.lower() == username.lower():
            continue
        created = c.get("created_at")
        if created:
            dt = datetime.fromisoformat(created)
            if dt >= since:
                return dt

    return None


def _check_assignment(
    repo: str, number: str, username: str, since: datetime,
) -> datetime | None:
    """Look for assignment events targeting the user."""
    events = gh_api_paginated(f"/repos/{repo}/issues/{number}/timeline")
    for e in events:
        if e.get("event") != "assigned":
            continue
        assignee = e.get("assignee", {})
        if assignee.get("login", "").lower() != username.lower():
            continue
        created = e.get("created_at")
        if created and datetime.fromisoformat(created) >= since:
            return datetime.fromisoformat(created)
    return None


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

    notifications = gh_api_paginated(f"/notifications?since={since_iso}&participating=true&all=true")

    # Filter to actionable reasons
    mention_reasons = {"mention", "review_requested", "assign", "team_mention", "comment", "author"}

    candidates = [n for n in notifications if n.get("reason") in mention_reasons]

    # Verify each candidate has an actual mention/request within the window
    results = []
    for n in candidates:
        subject = n.get("subject", {})
        repo = n.get("repository", {})
        api_url = subject.get("url", "")

        mention_dt = verify_mention_date(api_url, n["reason"], username, since_dt)
        if not mention_dt:
            continue

        html_url = get_html_url(api_url) if api_url else ""

        results.append({
            "title": subject.get("title", ""),
            "type": subject.get("type", ""),
            "reason": n.get("reason", ""),
            "repo_full_name": repo.get("full_name", ""),
            "repo_name": repo.get("name", ""),
            "url": html_url,
            "updated_at": n.get("updated_at", ""),
            "mention_date": mention_dt.isoformat(),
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
