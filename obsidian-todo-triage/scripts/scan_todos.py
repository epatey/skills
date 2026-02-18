#!/usr/bin/env python3
"""Scan an Obsidian vault for TODO-related information: open tasks, recent notes, and TODOs.md structure."""

import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

STATE_FILE_NAME = ".obsidian-todo-triage-state.json"


def find_vault_path():
    """Find the Obsidian vault path from Obsidian's config."""
    config_path = Path.home() / "Library/Application Support/obsidian/obsidian.json"
    if not config_path.exists():
        return None
    with open(config_path) as f:
        config = json.load(f)
    vaults = config.get("vaults", {})
    for vault in vaults.values():
        if vault.get("open"):
            return vault["path"]
    for vault in vaults.values():
        return vault["path"]
    return None


def load_state(vault_root: Path) -> dict:
    """Load the last-run state from the vault root."""
    state_path = vault_root / STATE_FILE_NAME
    if state_path.exists():
        with open(state_path) as f:
            return json.load(f)
    return {}


def save_state(vault_root: Path):
    """Save the current run timestamp to state file."""
    state_path = vault_root / STATE_FILE_NAME
    state = {"last_run": datetime.now().isoformat()}
    with open(state_path, "w") as f:
        json.dump(state, f, indent=2)


SKIP_FOLDERS_FOR_SUGGESTIONS = {"Recipes", "Spirits & Cocktails", "Excalidraw", "OneNote"}


def should_skip(filepath: Path, vault_root: Path) -> bool:
    """Check if a file should be skipped (hidden, backup, templates)."""
    rel = filepath.relative_to(vault_root)
    parts = rel.parts
    if any(part.startswith(".") for part in parts):
        return True
    if "backup" in str(rel).lower():
        return True
    if parts[0] == "Templates":
        return True
    return False


def should_skip_for_suggestions(filepath: Path, vault_root: Path) -> bool:
    """Check if a file should be skipped when scanning for TODO suggestions."""
    if should_skip(filepath, vault_root):
        return True
    rel = filepath.relative_to(vault_root)
    parts = rel.parts
    if parts[0] in SKIP_FOLDERS_FOR_SUGGESTIONS:
        return True
    return False


def get_file_mtime(filepath: Path) -> datetime:
    """Get the modification time of a file."""
    return datetime.fromtimestamp(filepath.stat().st_mtime)


TAG_PATTERN = re.compile(r"(?:^|\s)#([A-Za-z][\w/-]*)")


def extract_inline_tags(text: str) -> List[str]:
    """Extract inline #tags from a task line."""
    return sorted(set(TAG_PATTERN.findall(text)))


def extract_open_todos(content: str) -> List[Dict]:
    """Extract open TODO items with their line numbers, context, and inline tags."""
    todos = []
    lines = content.split("\n")
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        # Match unchecked checkboxes: - [ ] or * [ ]
        if re.match(r"^[-*]\s+\[ \]\s*", stripped):
            text = re.sub(r"^[-*]\s+\[ \]\s*", "", stripped)
            if text:  # Skip blank checkboxes
                tags = extract_inline_tags(text)
                todos.append({"line": i, "text": text, "tags": tags})
    return todos


def extract_headings_and_todos(content: str) -> List[Dict]:
    """Extract the heading structure and TODO items from TODOs.md."""
    sections = []
    current_heading = None
    current_todos = []
    lines = content.split("\n")

    for i, line in enumerate(lines, 1):
        # Skip tasks query blocks
        if line.strip().startswith("```"):
            continue

        heading_match = re.match(r"^(#{1,6})\s+(.+)", line)
        if heading_match:
            if current_heading or current_todos:
                sections.append({
                    "heading": current_heading,
                    "todos": current_todos,
                })
            current_heading = heading_match.group(2).strip()
            current_todos = []
            continue

        # Match checkboxes
        todo_match = re.match(r"^[-*]\s+\[([ x/\-])\]\s*(.*)", line.strip())
        if todo_match:
            status = todo_match.group(1)
            text = todo_match.group(2).strip()
            if text:
                current_todos.append({
                    "line": i,
                    "status": "done" if status == "x" else "open" if status == " " else "in_progress" if status == "/" else "cancelled",
                    "text": text,
                })

    # Don't forget the last section
    if current_heading or current_todos:
        sections.append({
            "heading": current_heading,
            "todos": current_todos,
        })

    return sections


def scan_recent_notes(vault_root: Path, since: datetime) -> List[Dict]:
    """Find notes modified since the given datetime and extract content for TODO suggestion."""
    recent = []
    for md_file in vault_root.rglob("*.md"):
        if should_skip_for_suggestions(md_file, vault_root):
            continue

        mtime = get_file_mtime(md_file)
        if mtime < since:
            continue

        rel = str(md_file.relative_to(vault_root))

        try:
            content = md_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        # Skip very short notes (likely empty/template-only)
        stripped = content.strip()
        if len(stripped) < 20:
            continue

        # Extract existing open TODOs so we know what's already tracked
        existing_todos = extract_open_todos(content)

        recent.append({
            "path": str(md_file),
            "relative_path": rel,
            "modified": mtime.isoformat(),
            "content": content,
            "existing_open_todos": existing_todos,
        })

    return sorted(recent, key=lambda x: x["modified"], reverse=True)


def scan_all_open_todos(vault_root: Path) -> List[Dict]:
    """Find all open TODO items across the entire vault."""
    all_todos = []
    for md_file in vault_root.rglob("*.md"):
        if should_skip(md_file, vault_root):
            continue

        rel = str(md_file.relative_to(vault_root))
        try:
            content = md_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        todos = extract_open_todos(content)
        if todos:
            # Determine the heading each TODO falls under
            lines = content.split("\n")
            current_heading = None
            heading_map = {}
            for i, line in enumerate(lines, 1):
                h_match = re.match(r"^#{1,6}\s+(.+)", line)
                if h_match:
                    current_heading = h_match.group(1).strip()
                heading_map[i] = current_heading

            for todo in todos:
                todo["heading"] = heading_map.get(todo["line"])

            all_todos.append({
                "path": str(md_file),
                "relative_path": rel,
                "todos": todos,
            })

    return sorted(all_todos, key=lambda x: x["relative_path"])


def scan_todos_md(vault_root: Path) -> Optional[Dict]:
    """Analyze the structure of TODOs.md."""
    todos_path = vault_root / "Todos" / "TODOs.md"
    if not todos_path.exists():
        return None

    content = todos_path.read_text(encoding="utf-8")

    # Check for tasks query block
    has_query = "```tasks" in content
    query_block = None
    if has_query:
        match = re.search(r"```tasks\n(.*?)```", content, re.DOTALL)
        if match:
            query_block = match.group(1).strip()

    sections = extract_headings_and_todos(content)

    open_count = sum(
        1 for s in sections for t in s["todos"] if t["status"] == "open"
    )
    done_count = sum(
        1 for s in sections for t in s["todos"] if t["status"] == "done"
    )

    return {
        "path": str(todos_path),
        "has_tasks_query": has_query,
        "query_block": query_block,
        "sections": sections,
        "open_count": open_count,
        "done_count": done_count,
        "total_count": open_count + done_count,
    }


def main():
    parser = argparse.ArgumentParser(description="Scan Obsidian vault for TODO triage")
    parser.add_argument("--vault-path", help="Path to vault (auto-detected if omitted)")
    parser.add_argument(
        "--checks",
        nargs="+",
        choices=["recent", "all_open", "todos_md"],
        default=["recent", "all_open", "todos_md"],
        help="Which checks to run (default: all)",
    )
    parser.add_argument(
        "--since-days",
        type=int,
        default=None,
        help="Override: scan notes modified in the last N days (ignores saved state)",
    )
    parser.add_argument(
        "--save-state",
        action="store_true",
        help="Save the current timestamp as last-run after scanning",
    )
    args = parser.parse_args()

    vault_path = args.vault_path or find_vault_path()
    if not vault_path:
        print("Error: Could not find Obsidian vault. Use --vault-path.", file=sys.stderr)
        sys.exit(1)

    vault_root = Path(vault_path)
    if not vault_root.exists():
        print(f"Error: Vault path does not exist: {vault_path}", file=sys.stderr)
        sys.exit(1)

    # Determine the "since" cutoff for recent notes
    state = load_state(vault_root)
    if args.since_days is not None:
        since = datetime.now() - timedelta(days=args.since_days)
    elif state.get("last_run"):
        since = datetime.fromisoformat(state["last_run"])
    else:
        since = datetime.now() - timedelta(days=7)

    results = {
        "vault_path": str(vault_root),
        "since": since.isoformat(),
        "last_run": state.get("last_run"),
    }

    if "recent" in args.checks:
        results["recent_notes"] = scan_recent_notes(vault_root, since)
        results["recent_notes_count"] = len(results["recent_notes"])

    if "all_open" in args.checks:
        results["all_open_todos"] = scan_all_open_todos(vault_root)
        total_open = sum(len(f["todos"]) for f in results["all_open_todos"])
        results["total_open_count"] = total_open

    if "todos_md" in args.checks:
        results["todos_md"] = scan_todos_md(vault_root)

    if args.save_state:
        save_state(vault_root)

    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
