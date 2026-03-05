---
name: obsidian-cleanup
description: Clean up an Obsidian vault by finding empty notes, duplicate files, and misplaced root-level notes. Use when user mentions Obsidian cleanup, vault maintenance, or tidying notes.
---

# Obsidian Vault Cleanup

Interactive cleanup of the user's Obsidian vault. Scans for issues and walks through each one for the user to decide what to do.

## Process

1. **Run the scanner**:

   ```
   python3 "$SKILL_DIR/scripts/scan_vault.py"
   ```

   The vault path is auto-detected from Obsidian's config. Use `--checks empty duplicates misplaced catchall folders daily` to run specific checks.

2. **Present a summary** of findings (count per category).

3. **Walk through each category interactively**:

   - **Empty notes**: Offer to delete. For daily notes with only `#daily` tag, confirm these are template-only before deleting.
   - **Duplicates** (same filename, different folders — backups excluded): Show both locations. Read both files to compare content. Offer to delete the redundant copy or merge content.
   - **Misplaced root notes**: Read the note content and suggest which vault folder it belongs in based on content/tags. Offer to move it. The existing vault folders are the valid destinations.
   - **Catch All triage**: For each note in Catch All/, read the full note content (not just the preview from the scan — the preview is only a summary). Using the content and tags, suggest a destination folder from `vault_folders` in the scan output. Offer to move it there. Allow the user to choose a different folder, create a new folder, or leave it in Catch All.
   - **Misplaced in Daily**: Notes in the `Daily/` folder tree that aren't actual daily notes (i.e., don't match `YYYY-MM-DD-DayName.md`). These get created when the user types a `[[new note]]` link while editing a daily note — Obsidian creates the new file in the same folder. Read the note content and suggest a destination folder based on content/tags. Offer to move it.
   - **Folder structure**: Walk through each sub-category of issue:
     - *Empty folders*: Before offering to delete, check if the folder contains any non-.md files (images, PDFs, etc.). If it does, mention them. Offer to delete the folder.
     - *Small folders* (1-2 notes): Read the notes and suggest merging into a related folder based on content similarity and naming.
     - *Backup folders*: Check if the original (non-backup) folder exists. If it does, offer to delete the backup. If not, suggest renaming it.
     - *Naming inconsistencies*: Show the inconsistency and suggest a renamed version (e.g., Title Case). Offer to rename.

4. **Confirm each action** before executing. Never batch-delete without per-item approval.

5. **Report** a final summary of actions taken.

## Important

- Never modify or delete files in the `Templates/` folder.
- Skip folders with "backup" in their name when scanning.
- Skip hidden folders (`.obsidian`, etc.).
- When moving files, use `mv` — do not copy and delete separately (to preserve iCloud sync state).
- Quote all file paths (vault path contains spaces and apostrophes).
- Always read the full Catch All note content before suggesting a destination — the scan preview is just a summary for display.
