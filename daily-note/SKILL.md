---
name: daily-note
description: Populate today's Obsidian daily note with a synthesized summary of the day's work. Scans git commits, categorizes by project, and prompts for non-git noteworthy items.
disable-model-invocation: true
---

# Daily Note

End-of-day ritual that populates the user's Obsidian daily note with a synthesized summary of what they did. Git commits are the primary data source, but the note should also capture non-code noteworthy items.

## Vault Info

- Vault auto-detected from Obsidian config (`~/Library/Application Support/obsidian/obsidian.json`)
- Daily notes live at: `Daily/YYYY/MM-MonthName/YYYY-MM-DD-DayName.md`
- Notes end with `#daily` tag — preserve this, always keep it as the last line
- Existing content in the note must be preserved — append and organize, never overwrite

## Config

The skill stores a persistent config at `$SKILL_DIR/config.json` that maps repos (and monorepo subpaths) to user-defined note sections. Example:

```json
{
  "categories": {
    "Inspect AI": {
      "repos": [{"repo": "inspect_ai"}],
      "note": "Inspect AI"
    },
    "Inspect Scout": {
      "repos": [{"repo": "inspect_scout"}],
      "note": "Inspect Scout"
    },
    "Homesite": {
      "repos": [{"repo": "mono", "paths": ["apps/homesite"]}],
      "note": "Homesite"
    }
  },
  "uncategorized_repos": []
}
```

- `repos` entries can have an optional `paths` array for monorepo subpath matching (glob patterns against top-level dirs touched by commits)
- A repo with no `paths` means all commits in that repo map to that category
- `note` is the Obsidian note title to link to. The heading in the daily note becomes `## [[Note Title]]` — this creates Obsidian's bidirectional linking so the daily note shows up in the project note's backlinks.
- `uncategorized_repos` tracks repos the user has seen but chosen not to categorize yet

If config.json doesn't exist yet, the skill will build it interactively during the first run.

## Process

If the user says "dry run" (or similar), run steps 1-4 as normal but skip step 5 — show the final note preview but don't write it. This lets the user see exactly what would be produced without touching the vault. Also skip writing config.json changes in dry-run mode.

### 1. Scan for commits

Run the scanner to find today's git activity:

```bash
python3 "$SKILL_DIR/scripts/scan_commits.py" --include-diffs
```

This scans all repos under `~/code` for commits by the current user today. It's fast — repos with no commits are skipped after a single `git log` check.

### 2. Categorize commits

Load `$SKILL_DIR/config.json`. For each repo with commits:

- If the repo maps to a known category, assign those commits there.
- For monorepo entries with `paths`, check which top-level dirs the commits touched (provided in the scan output as `top_level_dirs`) and match against the configured path globs.
- If a repo or monorepo subpath is unknown, show the user the repo name, the top-level dirs touched, and a sample of commit messages. Ask: "How should I categorize work in [repo]/[subpath]? You can pick an existing category or create a new one, or skip it." Then ask which Obsidian note to link to — search the vault for notes with related names and suggest matches. The user may pick an existing note or name a new one (Obsidian handles dangling links gracefully). Save both the category name and the `note` value to config.json. STOP and wait for the user's response before proceeding.

Commits that touch paths not matching any configured pattern within a monorepo should also be surfaced — they might indicate a new project the user wants to track.

### 3. Synthesize summaries

For each category that has commits today, draft a narrative summary. The goal is to capture what *actually happened* — the kind of thing the user would write themselves if they had time.

**Analyzing commits:**
- Read the diff stats and commit messages carefully. The diffs tell you what changed; the messages tell you what the author *thought* they were doing. Both matter.
- Identify the real work vs. mechanical noise. Iterative rebuild commits ("build again?", "and again???", "this time for sure") are noise — they mean the author was debugging a build issue, not making 5 separate contributions. Collapse these into what they represent: "wrestled with the build" or just fold them into the broader narrative.
- Look for the arc of the day. Did commits start with scaffolding and end with a working feature? Was it a debugging day? A refactoring day? Capture the shape, not the list.

**Writing the summary:**
- Be specific about what was accomplished. "Worked on caching" is bad. "Switched dist assets to content-hashed filenames and wired immutable cache headers into both the aiohttp and FastAPI servers" is good. The diff stats tell you exactly what files changed — use that to be precise.
- 1-4 sentences per category. More is fine if the day was substantial.
- Match the user's voice — look at existing daily note entries for tone. They tend toward casual, technical, and direct. They write for their future self, not an audience.
- Don't include commit hashes, branch names, or raw commit messages.

Present each summary to the user for approval. They may want to expand, condense, reword, or add context that isn't in the commits. This is a conversation, not a report generator. STOP and wait for the user's response before proceeding to the next step.

### 4. Prompt for non-git items

After git-based content is handled, ask: "Anything else noteworthy today? Meetings, discoveries, decisions, things you want to remember?" This is open-ended. If the user has something, help them write it up in the same style as the rest of the note. If not, move on.

### 5. Write to the daily note

Determine today's note path: `Daily/YYYY/MM-MonthName/YYYY-MM-DD-DayName.md`

- If the file doesn't exist, create it
- Read existing content
- Append new sections after existing content but before the `#daily` tag
- Each category becomes a section. Use `## [[Note Title]]` headings using the `note` value from config — this creates Obsidian backlinks from the daily note to the project note.
- If there's already a section with that heading, append to it rather than creating a duplicate
- Keep `#daily` as the very last line

Present the final note to the user before writing. STOP and wait for confirmation before saving.

## Important

- Never modify the Templates/ folder.
- Quote all file paths — the vault path contains spaces and apostrophes.
- The config file is the skill's memory. Update it whenever the user makes a categorization decision so they're never asked twice about the same repo/subpath.
- If the scanner finds no commits, still run step 4 — the user may have had a non-coding day worth noting.
- Month folder names use zero-padded month number and full month name: `03-March`, `11-November`.
- Day names in filenames are full names: `Monday`, `Tuesday`, etc.
