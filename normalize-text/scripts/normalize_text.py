#!/usr/bin/env python3
"""Normalize text in files — fractions, and future normalizations.

Usage:
    python normalize_text.py --file-path file1.md file2.md
    python normalize_text.py --file-path file1.md --dry-run
"""

import argparse
import json
import re
import sys

# ---------------------------------------------------------------------------
# Normalizers — each takes a line and returns the transformed line.
# Add new normalizers to NORMALIZERS list at the bottom.
# ---------------------------------------------------------------------------

# Unicode vulgar fraction replacements
_FRACTION_MAP = {
    "1/2": "½",   "1/3": "⅓",   "2/3": "⅔",
    "1/4": "¼",   "3/4": "¾",
    "1/5": "⅕",   "2/5": "⅖",   "3/5": "⅗",   "4/5": "⅘",
    "1/6": "⅙",   "5/6": "⅚",
    "1/7": "⅐",
    "1/8": "⅛",   "3/8": "⅜",   "5/8": "⅝",   "7/8": "⅞",
    "1/9": "⅑",   "1/10": "⅒",
}
_FRACTION_RE = re.compile(
    r'(?<!\w)('
    + '|'.join(re.escape(k) for k in sorted(_FRACTION_MAP, key=len, reverse=True))
    + r')(?!\w)'
)


def normalize_fractions(line: str) -> str:
    """Replace ASCII fractions with single Unicode codepoints."""
    return _FRACTION_RE.sub(lambda m: _FRACTION_MAP[m.group(1)], line)


# Ordered list of normalizer functions applied to each non-URL line.
NORMALIZERS = [
    normalize_fractions,
]

# ---------------------------------------------------------------------------
# URL detection — skip lines containing URLs to avoid corruption
# ---------------------------------------------------------------------------

_URL_RE = re.compile(r'https?://')


def _is_url_line(line: str) -> bool:
    return bool(_URL_RE.search(line)) or line.strip().startswith("Source:")


# ---------------------------------------------------------------------------
# Core processing
# ---------------------------------------------------------------------------

def normalize_text(text: str) -> tuple[str, list[dict]]:
    """Apply all normalizers to *text*, skipping URL lines.

    Returns (new_text, changes) where changes is a list of
    {line: int, old: str, new: str} dicts (1-indexed line numbers).
    """
    lines = text.split("\n")
    changes: list[dict] = []
    result: list[str] = []

    for idx, line in enumerate(lines, start=1):
        if _is_url_line(line):
            result.append(line)
            continue

        new_line = line
        for fn in NORMALIZERS:
            new_line = fn(new_line)

        if new_line != line:
            changes.append({"line": idx, "old": line, "new": new_line})
        result.append(new_line)

    return "\n".join(result), changes


def process_file(path: str, dry_run: bool = False) -> dict:
    """Process a single file and return a summary dict."""
    with open(path, "r", encoding="utf-8") as f:
        original = f.read()

    new_text, changes = normalize_text(original)

    if not dry_run and changes:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new_text)

    return {
        "file": path,
        "replacements_count": len(changes),
        "dry_run": dry_run,
        "changes": changes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Normalize text in files")
    parser.add_argument(
        "--file-path", nargs="+", required=True,
        help="One or more file paths to normalize",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Preview changes without modifying files",
    )
    args = parser.parse_args()

    results = [process_file(p, dry_run=args.dry_run) for p in args.file_path]
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
