#!/usr/bin/env python3
"""Scan an Obsidian vault for cleanup issues: empty notes, duplicates, misplaced files."""

import argparse
import itertools
import json
import re
import sys
from collections import defaultdict
from pathlib import Path


def find_vault_path():
    """Find the Obsidian vault path from Obsidian's config."""
    config_path = Path.home() / "Library/Application Support/obsidian/obsidian.json"
    if not config_path.exists():
        return None
    with open(config_path) as f:
        config = json.load(f)
    vaults = config.get("vaults", {})
    # Return the first open vault, or the first vault
    for vault in vaults.values():
        if vault.get("open"):
            return vault["path"]
    for vault in vaults.values():
        return vault["path"]
    return None


def is_backup_folder(path: str) -> bool:
    """Check if any component of the path contains 'backup' (case-insensitive)."""
    return "backup" in path.lower()


def is_daily_note(filepath: Path, vault_root: Path) -> bool:
    """Check if a file is in the Daily notes folder."""
    try:
        rel = filepath.relative_to(vault_root)
        return rel.parts[0] == "Daily"
    except (ValueError, IndexError):
        return False


def is_empty_note(filepath: Path, vault_root: Path) -> bool:
    """Check if a note is empty or a daily note with only template content."""
    try:
        content = filepath.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False

    # Strip whitespace
    stripped = content.strip()

    # Completely empty
    if not stripped:
        return True

    # For daily notes: check if content is only the #daily tag (template-only)
    if is_daily_note(filepath, vault_root):
        # Remove all #daily tags and whitespace; if nothing remains, it's empty
        without_tag = re.sub(r"#daily\b", "", stripped).strip()
        if not without_tag:
            return True

    return False


def build_incoming_links(vault_root: Path) -> dict[str, set[str]]:
    """Build a map of note stem -> set of files that link to it via [[wikilinks]]."""
    # Pattern matches [[Target]] and [[Target|Display Text]]
    wikilink_pattern = re.compile(r"\[\[([^\]|#]+?)(?:#[^\]|]*)?(?:\|[^\]]+?)?\]\]")
    incoming: dict[str, set[str]] = defaultdict(set)

    for md_file in vault_root.rglob("*.md"):
        rel = str(md_file.relative_to(vault_root))
        if any(part.startswith(".") for part in md_file.relative_to(vault_root).parts):
            continue
        if is_backup_folder(rel):
            continue
        try:
            content = md_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for match in wikilink_pattern.finditer(content):
            target = match.group(1).strip()
            # Normalize: links can use paths like "folder/note" — take the stem
            target_stem = Path(target).stem
            incoming[target_stem].add(rel)

    return incoming


def scan_empty_notes(vault_root: Path) -> list[dict]:
    """Find all empty notes that have no incoming links from other files."""
    incoming = build_incoming_links(vault_root)
    issues = []
    for md_file in vault_root.rglob("*.md"):
        # Skip hidden folders and backup folders
        rel = str(md_file.relative_to(vault_root))
        if any(part.startswith(".") for part in md_file.relative_to(vault_root).parts):
            continue
        if is_backup_folder(rel):
            continue
        if md_file.name == "Daily Note Template.md":
            continue

        if is_empty_note(md_file, vault_root):
            # Skip if other notes link to this one
            note_stem = md_file.stem
            linkers = incoming.get(note_stem, set())
            # Exclude self-links
            linkers = linkers - {rel}
            if linkers:
                continue

            is_daily = is_daily_note(md_file, vault_root)
            issues.append({
                "type": "empty_note",
                "path": str(md_file),
                "relative_path": rel,
                "is_daily": is_daily,
                "reason": "daily note with only template content" if is_daily else "empty file",
            })
    return sorted(issues, key=lambda x: x["relative_path"])


def scan_duplicates(vault_root: Path) -> list[dict]:
    """Find files with identical names in different non-backup folders."""
    name_to_paths = defaultdict(list)
    for md_file in vault_root.rglob("*.md"):
        rel = str(md_file.relative_to(vault_root))
        if any(part.startswith(".") for part in md_file.relative_to(vault_root).parts):
            continue
        if is_backup_folder(rel):
            continue
        name_to_paths[md_file.name].append({
            "path": str(md_file),
            "relative_path": rel,
        })

    issues = []
    for name, locations in sorted(name_to_paths.items()):
        if len(locations) > 1:
            issues.append({
                "type": "duplicate",
                "filename": name,
                "locations": locations,
            })
    return issues


def scan_root_notes(vault_root: Path) -> list[dict]:
    """Find markdown files at the vault root that should be in a subfolder."""
    issues = []
    for item in sorted(vault_root.iterdir()):
        if item.is_file() and item.suffix == ".md":
            issues.append({
                "type": "misplaced_root",
                "path": str(item),
                "filename": item.name,
            })
    return issues


def get_vault_folders(vault_root: Path) -> list[str]:
    """Return sorted list of top-level folder names, excluding hidden and backup folders."""
    folders = []
    for item in vault_root.iterdir():
        if not item.is_dir():
            continue
        if item.name.startswith("."):
            continue
        if is_backup_folder(item.name):
            continue
        folders.append(item.name)
    return sorted(folders)


def scan_misplaced_in_daily(vault_root: Path) -> list[dict]:
    """Find non-daily-note files that ended up in the Daily/ folder tree."""
    daily_dir = vault_root / "Daily"
    if not daily_dir.is_dir():
        return []

    daily_pattern = re.compile(r"^\d{4}-\d{2}-\d{2}(-\w+)?\.md$")
    tag_pattern = re.compile(r"(?:^|\s)#([A-Za-z][\w/-]*)", re.MULTILINE)
    issues = []

    for md_file in sorted(daily_dir.rglob("*.md")):
        if daily_pattern.match(md_file.name):
            continue
        rel = str(md_file.relative_to(vault_root))
        try:
            content = md_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            content = ""
        preview = content.strip()[:200]
        tags = sorted(set(tag_pattern.findall(content)))
        issues.append({
            "type": "misplaced_in_daily",
            "path": str(md_file),
            "relative_path": rel,
            "filename": md_file.name,
            "preview": preview,
            "tags": tags,
        })
    return issues


def scan_catch_all(vault_root: Path) -> list[dict]:
    """List notes in Catch All/ with preview and tags for triage."""
    catch_all = vault_root / "Catch All"
    if not catch_all.is_dir():
        return []

    tag_pattern = re.compile(r"(?:^|\s)#([A-Za-z][\w/-]*)", re.MULTILINE)
    issues = []
    for md_file in sorted(catch_all.iterdir()):
        if not md_file.is_file() or md_file.suffix != ".md":
            continue
        try:
            content = md_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        # Build preview: skip YAML frontmatter, take first ~200 chars
        text = content
        if text.startswith("---"):
            end = text.find("---", 3)
            if end != -1:
                text = text[end + 3:]
        preview = text.strip()[:200]

        # Extract tags
        tags = sorted(set(tag_pattern.findall(content)))

        rel = str(md_file.relative_to(vault_root))
        issues.append({
            "type": "catch_all",
            "path": str(md_file),
            "relative_path": rel,
            "filename": md_file.name,
            "preview": preview,
            "tags": tags,
        })
    return issues


def scan_folder_structure(vault_root: Path) -> list[dict]:
    """Analyze top-level folder structure for issues."""
    issues = []
    skip_folders = {".obsidian", "Templates", "Catch All"}

    # Collect folder names for naming consistency check
    folder_names = []
    for item in sorted(vault_root.iterdir()):
        if not item.is_dir():
            continue
        if item.name.startswith("."):
            continue
        if item.name in skip_folders:
            continue
        folder_names.append(item.name)

    # Determine if Title Case is the dominant convention
    title_case_count = sum(1 for n in folder_names if n[0:1].isupper())
    majority_title_case = title_case_count > len(folder_names) / 2

    for folder_name in folder_names:
        folder_path = vault_root / folder_name

        if is_backup_folder(folder_name):
            note_count = sum(1 for _ in folder_path.rglob("*.md"))
            issues.append({
                "type": "backup_folder",
                "folder_name": folder_name,
                "note_count": note_count,
            })
            continue

        # Count notes efficiently — only need up to 3 to classify
        md_iter = folder_path.rglob("*.md")
        first_three = list(itertools.islice(md_iter, 3))
        note_count = len(first_three)

        if note_count == 0:
            issues.append({
                "type": "empty_folder",
                "folder_name": folder_name,
            })
        elif note_count <= 2:
            notes = [str(f.relative_to(vault_root)) for f in first_three]
            issues.append({
                "type": "small_folder",
                "folder_name": folder_name,
                "note_count": note_count,
                "notes": notes,
            })

        # Naming inconsistency: all-lowercase when majority is Title Case
        if majority_title_case and folder_name == folder_name.lower() and folder_name[0:1].isalpha():
            issues.append({
                "type": "naming_inconsistency",
                "folder_name": folder_name,
                "reason": "all-lowercase when other folders use Title Case",
            })

    return issues


def main():
    parser = argparse.ArgumentParser(description="Scan Obsidian vault for cleanup issues")
    parser.add_argument("--vault-path", help="Path to vault (auto-detected if omitted)")
    parser.add_argument(
        "--checks",
        nargs="+",
        choices=["empty", "duplicates", "misplaced", "catchall", "folders", "daily"],
        default=["empty", "duplicates", "misplaced", "catchall", "folders", "daily"],
        help="Which checks to run (default: all)",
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

    results = {"vault_path": str(vault_root), "vault_folders": get_vault_folders(vault_root), "issues": {}}

    if "empty" in args.checks:
        results["issues"]["empty_notes"] = scan_empty_notes(vault_root)

    if "duplicates" in args.checks:
        results["issues"]["duplicates"] = scan_duplicates(vault_root)

    if "misplaced" in args.checks:
        results["issues"]["misplaced_root_notes"] = scan_root_notes(vault_root)

    if "catchall" in args.checks:
        results["issues"]["catch_all"] = scan_catch_all(vault_root)

    if "folders" in args.checks:
        results["issues"]["folder_structure"] = scan_folder_structure(vault_root)

    if "daily" in args.checks:
        results["issues"]["misplaced_in_daily"] = scan_misplaced_in_daily(vault_root)

    # Summary
    summary = {}
    for category, items in results["issues"].items():
        summary[category] = len(items)
    results["summary"] = summary

    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
