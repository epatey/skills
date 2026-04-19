#!/usr/bin/env python3
"""Scan Claude Code session .jsonl files for today's conversations. Outputs JSON."""

import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path


import re

_TAG_RE = re.compile(r"<[^>]+>.*?</[^>]+>", re.DOTALL)


def _extract_user_text(obj: dict) -> str:
    """Extract meaningful user text from a message, skipping IDE/system tags."""
    content = obj.get("message", {}).get("content", "")
    if isinstance(content, str):
        text = _TAG_RE.sub("", content).strip()
        return text
    for c in content:
        if not isinstance(c, dict) or c.get("type") != "text":
            continue
        text = _TAG_RE.sub("", c["text"]).strip()
        if text:
            return text
    return ""


def parse_jsonl(path: Path, scan_date: date, min_messages: int) -> dict | None:
    """Parse a session .jsonl file, returning session info or None if filtered out."""
    first_prompt = ""
    project_path = ""
    git_branch = ""
    session_id = path.stem
    msg_count = 0
    created = ""
    modified = ""

    try:
        with open(path) as f:
            for line in f:
                obj = json.loads(line)
                msg_type = obj.get("type")

                if msg_type not in ("user", "assistant"):
                    continue

                msg_count += 1
                ts = obj.get("timestamp", "")
                if ts and not created:
                    created = ts
                if ts:
                    modified = ts

                if not project_path:
                    project_path = obj.get("cwd", "")
                if not git_branch:
                    git_branch = obj.get("gitBranch", "")

                if msg_type == "user" and not first_prompt:
                    text = _extract_user_text(obj)
                    if text:
                        first_prompt = text
    except (json.JSONDecodeError, OSError):
        return None

    if msg_count < min_messages:
        return None

    # Filter by date — created is an ISO timestamp string or epoch ms
    if not created:
        return None

    if isinstance(created, (int, float)):
        created_date = datetime.fromtimestamp(created / 1000, tz=timezone.utc).date()
        created = datetime.fromtimestamp(created / 1000, tz=timezone.utc).isoformat()
    else:
        created_date = datetime.fromisoformat(created.replace("Z", "+00:00")).date()

    if created_date != scan_date:
        return None

    if not first_prompt:
        return None

    # Truncate long prompts to a reasonable title length
    title = first_prompt[:200]
    if len(first_prompt) > 200:
        title += "..."

    return {
        "session_id": session_id,
        "title": title,
        "project_path": project_path,
        "message_count": msg_count,
        "created": created,
        "modified": modified,
        "git_branch": git_branch,
    }


def scan_sessions(
    claude_dir: Path, scan_date: date, min_messages: int
) -> list[dict]:
    """Scan all project .jsonl files for sessions on scan_date."""
    projects_dir = claude_dir / "projects"
    if not projects_dir.is_dir():
        return []

    results: list[dict] = []
    for jsonl_path in projects_dir.glob("*/*.jsonl"):
        session = parse_jsonl(jsonl_path, scan_date, min_messages)
        if session:
            results.append(session)

    return results


def map_to_repos(sessions: list[dict], base_dir: str) -> dict[str, list[dict]]:
    """Group sessions by repo name (top-level dir under base_dir).

    For paths like /Users/x/code/mono/apps/homesite, the repo is "mono"
    and subpath is "apps/homesite".
    """
    base = Path(base_dir)
    by_repo: dict[str, list[dict]] = {}

    for s in sessions:
        pp = Path(s["project_path"])
        try:
            rel = pp.relative_to(base)
        except ValueError:
            by_repo.setdefault(s["project_path"], []).append(s)
            continue

        repo_name = rel.parts[0] if rel.parts else pp.name
        subpath = str(Path(*rel.parts[1:])) if len(rel.parts) > 1 else ""
        s["repo_name"] = repo_name
        s["subpath"] = subpath
        by_repo.setdefault(repo_name, []).append(s)

    return by_repo


def main():
    parser = argparse.ArgumentParser(
        description="Scan Claude Code sessions for today's conversations"
    )
    parser.add_argument(
        "--claude-dir",
        default=str(Path.home() / ".claude"),
        help="Path to ~/.claude directory",
    )
    parser.add_argument(
        "--base-dir",
        default=str(Path.home() / "code"),
        help="Base code directory (for mapping projectPath to repo names)",
    )
    parser.add_argument(
        "--date",
        default=str(date.today()),
        help="Date to scan (YYYY-MM-DD), defaults to today",
    )
    parser.add_argument(
        "--min-messages",
        type=int,
        default=5,
        help="Minimum message count to include a session (default: 5)",
    )
    args = parser.parse_args()

    scan_date = date.fromisoformat(args.date)
    sessions = scan_sessions(Path(args.claude_dir), scan_date, args.min_messages)
    by_repo = map_to_repos(sessions, args.base_dir)

    output = {
        "scan_date": args.date,
        "total_sessions": len(sessions),
        "repos_with_sessions": len(by_repo),
        "results": by_repo,
    }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
