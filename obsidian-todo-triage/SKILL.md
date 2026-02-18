---
name: obsidian-todo-triage
description: Triage TODOs in an Obsidian vault — scan recent notes for missed action items, suggest new TODOs inline, and tag untagged tasks for organization. Use when user mentions Obsidian TODOs, task triage, TODO organization, or missed action items.
---

# Obsidian TODO Triage

Interactive triage of TODOs in the user's Obsidian vault. Scans for missed action items in recent notes and helps tag/organize open tasks.

## Process

1. **Run the scanner**:

   ```
   python3 "$SKILL_DIR/scripts/scan_todos.py"
   ```

   The vault path is auto-detected from Obsidian's config. Use `--checks recent all_open todos_md` to run specific checks. Use `--since-days N` to override the lookback window.

2. **Present a summary** of findings:
   - How many recent notes were scanned (and the time window)
   - Total open TODOs across the vault, noting which have tags and which don't
   - Current state of TODOs.md (query block, open/done counts)

3. **Ask the user which workflows they want to run** (one or more):
   - Suggest new TODOs from recent notes
   - Tag untagged TODOs
   - Clean up TODOs.md

4. **Walk through each selected workflow interactively**.

## Workflow: Suggest New TODOs

For each recent note that has content but no (or few) existing `- [ ]` items:

1. Read the full note content (provided in the scan results).
2. Look for **implicit action items** — phrases like "I should...", "need to...", "TODO:", "look into...", future plans, commitments, or anything that reads like an intended task that isn't already a checkbox.
3. For each suggestion, present:
   - The source note and relevant excerpt
   - The proposed TODO text as a `- [ ]` checkbox, including a suggested inline tag (e.g., `#work`, `#reading`)
   - Where in the note it would be inserted (after the relevant paragraph)
4. If the user accepts, insert the `- [ ]` line into the source note at the suggested location.
5. If the user rejects, skip and move on.

**Do NOT suggest TODOs for:**
- Things that are clearly completed or past tense
- General observations or reference material
- Code snippets or technical notes that aren't action items

## Workflow: Tag Untagged TODOs

The Obsidian Tasks plugin supports `group by tags` in query blocks. Tasks with inline `#tags` (e.g., `- [ ] Read the paper #reading`) get grouped by those tags in the rendered query view. This workflow adds tags to existing untagged TODOs.

1. From the scan results, identify all open TODOs that have an empty `tags` array.
2. For each untagged TODO, suggest an inline tag based on its content. Common tags:
   - `#reading` — books, articles, papers
   - `#work` — job/project tasks
   - `#home` — personal/household
   - `#coding` — side projects, technical tasks
   - Let the content drive the tag — don't force items into ill-fitting categories. Suggest new tags if none of the above fit.
3. Present each suggestion: the current task text, the proposed tag, and the resulting line.
4. If the user accepts, edit the source file to append the tag to the task line.
5. If the user rejects or wants a different tag, accommodate.

**Tag placement:** Append the tag at the end of the task text, e.g.:
- Before: `- [ ] superintelligence - most important book of the century`
- After: `- [ ] superintelligence - most important book of the century #reading`

## Workflow: Clean Up TODOs.md

1. Update the Tasks query block to use `group by tags` (with a fallback to heading for untagged items):
   ```
   ```tasks
   not done
   group by tags
   ```
   ```
2. Remove completed (`- [x]`) items — they are historical and already hidden by the `not done` query.
3. Remove stray text that isn't a TODO or heading (e.g., leftover notes).
4. Preserve the `#daily` tag at the bottom if present.
5. Present the proposed changes and confirm before writing.

## After All Workflows Complete

1. **Save state** by running the scanner with `--save-state`:
   ```
   python3 "$SKILL_DIR/scripts/scan_todos.py" --save-state --checks recent
   ```
   This records the current timestamp so the next run only scans new/modified notes.

2. **Report** a final summary of actions taken.

## Important

- Never modify or delete files in the `Templates/` folder.
- Skip hidden folders (`.obsidian`, etc.) and backup folders.
- Quote all file paths (vault path contains spaces and apostrophes).
- Confirm each action before executing. Never batch-modify without per-item approval.
- The scanner excludes `Recipes/`, `Spirits & Cocktails/`, `Excalidraw/`, and `OneNote/` folders from the recent notes scan — these don't contain actionable TODOs.
- The user has the Obsidian Tasks plugin installed with emoji format (`✅ date`). Tags on task lines are used by the plugin for `group by tags`.
