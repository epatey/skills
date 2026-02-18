---
name: normalize-text
description: Normalize text in files — replaces ASCII fractions (1/2) with Unicode equivalents (½) and other text normalizations. Skips URLs to avoid corruption.
---

# Normalize Text

Apply text normalizations to the file(s) at `$ARGUMENTS`.

## Process

1. **Run the normalizer**:

   ```
   python "$SKILL_DIR/scripts/normalize_text.py" --file-path $ARGUMENTS
   ```

   Add `--dry-run` to preview changes without modifying files.

2. **Review the JSON output** to see what changed (file, replacement count, per-line diffs).

3. **Report what happened**: Tell the user how many replacements were made in each file.

## Normalizations Applied

- **Fractions**: ASCII fractions like `1/2`, `3/4` are replaced with Unicode equivalents (`½`, `¾`).
- Lines containing URLs are skipped to avoid corrupting links.
