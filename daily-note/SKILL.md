---
name: daily-note
description: "Populate today's Obsidian daily note — supports morning mode (GitHub @mentions as TODO items for focus) and evening mode (synthesized summary of the day's work from git commits and Claude Code sessions). Use when user says good morning, daily note, end of day, or similar."
disable-model-invocation: true
---

# Daily Note

Two modes for maintaining the user's Obsidian daily note:

- **Morning** — fetch GitHub @mentions and create today's focus TODOs
- **Evening** — synthesize the day's work from git commits and Claude Code sessions

Detect mode from the user's prompt. "Good morning", "morning", "start my day" → morning. "Daily note", "end of day", "what did I do" → evening. If ambiguous, ask.

## Vault Info

- Vault auto-detected from Obsidian config (`~/Library/Application Support/obsidian/obsidian.json`)
- Daily notes live at: `Daily/YYYY/MM-MonthName/YYYY-MM-DD-DayName.md`
- Notes end with `#daily` tag — preserve this, always keep it as the last line
- Existing content in the note must be preserved — append and organize, never overwrite

## Config

The skill stores a persistent config at `$SKILL_DIR/config.json` that maps repos (and monorepo subpaths) to user-defined note sections. Example:

```json
{
  "github_username": "epatey",
  "categories": {
    "Inspect AI": {
      "repos": [{ "repo": "inspect_ai" }],
      "note": "Inspect AI",
      "tag": "inspect-ai"
    },
    "Skills": {
      "repos": [{ "repo": "skills" }],
      "note": "Skills",
      "tag": "skills"
    },
    "Homesite": {
      "repos": [{ "repo": "mono", "paths": ["apps/homesite"] }],
      "note": "Homesite",
      "tag": "homesite"
    }
  },
  "uncategorized_repos": []
}
```

- `repos` entries can have an optional `paths` array for monorepo subpath matching (glob patterns against top-level dirs touched by commits)
- A repo with no `paths` means all commits in that repo map to that category
- `note` is the Obsidian note title to link to. The heading in the daily note becomes `## [[Note Title]]` — this creates Obsidian's bidirectional linking so the daily note shows up in the project note's backlinks.
- `tag` is the Obsidian tag (without `#`) appended to TODO items from this category. When creating a new category, ask the user what tag to use.
- `github_username` — auto-detected via `gh api user --jq '.login'` on first run. Confirm with the user before saving.
- `uncategorized_repos` tracks repos the user has seen but chosen not to categorize yet

If config.json doesn't exist yet, the skill will build it interactively during the first run.

---

## Morning Mode

### 1. Ensure config

Load `$SKILL_DIR/config.json`. If `github_username` is missing:

1. Run `gh api user --jq '.login'` to detect it
2. Show the detected username and ask the user to confirm before proceeding
3. Save to config.json

### 2. Scan GitHub mentions

```bash
python3 "$SKILL_DIR/scripts/scan_mentions.py" --username "$GITHUB_USERNAME"
```

If the user specifies a custom time range (e.g., "last 7 days", "since Monday"), pass `--since-date YYYY-MM-DD`:

```bash
python3 "$SKILL_DIR/scripts/scan_mentions.py" --username "$GITHUB_USERNAME" --since-date 2026-03-02
```

The scanner fetches GitHub notifications where the user is participating (mentions, review requests, assignments, team mentions) since the given date (defaults to yesterday). Each result includes: title, type (PR/Issue), reason, repo name, and HTML URL.

### 3. Categorize mentions

For each mention, match `repo_name` from the notification against `repos[].repo` in config categories.

- Matched → group under that category, use its `tag`
- Unmatched → group under "GitHub Mentions" (uncategorized), use `#github` as the tag. Ask the user if they want to add a category for the repo (same interactive flow as evening mode).

### 4. Format as TODOs

All TODOs go in a single `## TODOs` section at the top of the daily note — never spread across project headings. The `#tag` on each line provides the project association.

```markdown
## TODOs
- [ ] [PR/Issue title](url) — type (reason) #tag
- [ ] [PR/Issue title](url) — type (reason) #tag
```

- `type` is "PR" or "Issue"
- `reason` is human-readable: "mentioned", "review requested", "assigned", "team mentioned"
- Each TODO line ends with the category's `#tag`

If there are no mentions, the note can just have `#daily` — no need for a placeholder section.

### 5. Write to daily note

Determine today's note path: `Daily/YYYY/MM-MonthName/YYYY-MM-DD-DayName.md`

- If the file doesn't exist, create it with `#daily` as the last line
- If a `## TODOs` section already exists, append new TODOs into it rather than creating a duplicate
- `## TODOs` is always the first section in the note
- Insert other sections after TODOs but before `#daily`

Present the final note to the user before writing. STOP and wait for confirmation before saving.

---

## Evening Mode

If the user says "dry run" (or similar), run steps 1-4 as normal but skip step 5 — show the final note preview but don't write it. Also skip writing config.json changes in dry-run mode.

### 1. Scan for activity

Run both scanners to find today's work:

```bash
python3 "$SKILL_DIR/scripts/scan_commits.py" --include-diffs
python3 "$SKILL_DIR/scripts/scan_sessions.py"
```

The commit scanner finds git activity across all repos under `~/code`. The session scanner reads Claude Code's `~/.claude/projects/*/sessions-index.json` files for conversations with 5+ messages. Projects without a sessions-index are silently skipped.

The session scanner groups results by repo name (derived from each session's `projectPath`). Each session entry includes `title` (first user prompt), `session_id`, `git_branch`, and `message_count`.

### 2. Categorize activity

Load `$SKILL_DIR/config.json`. For each repo with commits **or** sessions:

- If the repo maps to a known category, assign those commits and sessions there.
- For monorepo entries with `paths`, check which top-level dirs the commits touched (provided in the scan output as `top_level_dirs`) and match against the configured path globs. Sessions with a `subpath` should be matched the same way.
- If a repo or monorepo subpath is unknown, show the user the repo name, the top-level dirs touched, and a sample of commit messages. Ask: "How should I categorize work in [repo]/[subpath]? You can pick an existing category or create a new one, or skip it." Then ask which Obsidian note to link to — search the vault for notes with related names and suggest matches. The user may pick an existing note or name a new one (Obsidian handles dangling links gracefully). Also ask what tag to use. Save the category name, `note`, and `tag` values to config.json. STOP and wait for the user's response before proceeding.

Commits that touch paths not matching any configured pattern within a monorepo should also be surfaced — they might indicate a new project the user wants to track.

### 3. Synthesize summaries

For each category that has commits or sessions today, draft a narrative summary. The goal is to capture what _actually happened_ — the kind of thing the user would write themselves if they had time.

**Analyzing commits:**

- Read the diff stats and commit messages carefully. The diffs tell you what changed; the messages tell you what the author _thought_ they were doing. Both matter.
- Identify the real work vs. mechanical noise. Iterative rebuild commits ("build again?", "and again???", "this time for sure") are noise — they mean the author was debugging a build issue, not making 5 separate contributions. Collapse these into what they represent: "wrestled with the build" or just fold them into the broader narrative.
- Look for the arc of the day. Did commits start with scaffolding and end with a working feature? Was it a debugging day? A refactoring day? Capture the shape, not the list.

**Analyzing Claude Code sessions:**

- Session titles are the user's first prompt — they give a quick sense of what the conversation was about. Sometimes the first prompt is a skill preamble or system text rather than a real user query; use judgment to look past noise.
- Sessions often correlate with git activity. A session titled "Fix cache header middleware" probably produced some of the commits you're already summarizing. Don't double-count — weave them together. The session adds context about _how_ the work happened (e.g., debugging with Claude, pair-programming a feature).
- Sessions that don't correlate with commits are especially interesting — they might represent research, design discussions, debugging that didn't land yet, or learning.

**Writing the summary:**

- Be specific about what was accomplished. "Worked on caching" is bad. "Switched dist assets to content-hashed filenames and wired immutable cache headers into both the aiohttp and FastAPI servers" is good. The diff stats tell you exactly what files changed — use that to be precise.
- When a category has multiple disparate items (different branches, unrelated tasks), use bullet points rather than a paragraph. A single coherent arc can be a paragraph; a grab-bag of activities should be a bulleted list.
- 1-4 sentences or bullets per category. More is fine if the day was substantial.
- Match the user's voice — look at existing daily note entries for tone. They tend toward casual, technical, and direct. They write for their future self, not an audience.
- Don't include commit hashes, branch names, or raw commit messages.

**Including Coding Agent Sessions:**

- Under each `## [[Project]]` section, add a `##### Coding Agent Sessions` subheading for session links.
- List notable sessions as:
  ```
  Session description (N msgs) — `claude -r SHORT_ID`
  ```
  where SHORT_ID is the first 8 characters of the session UUID. `claude -r` does fuzzy matching so the full ID isn't needed.
- Only include sessions that are genuinely interesting — skip trivial ones (short troubleshooting, config checks). Use judgment: a 57-message session about game development is worth linking; a 5-message MCP config check probably isn't.
- If a category has no notable sessions, omit the subheading entirely.

Present each summary to the user for approval. They may want to expand, condense, reword, or add context that isn't in the commits. This is a conversation, not a report generator. STOP and wait for the user's response before proceeding to the next step.

### 4. Prompt for non-git items

After git-based content is handled, ask: "Anything else noteworthy today? Meetings, discoveries, decisions, things you want to remember?" This is open-ended. If the user has something, help them write it up in the same style as the rest of the note. If not, move on.

### 5. Write to the daily note

Determine today's note path: `Daily/YYYY/MM-MonthName/YYYY-MM-DD-DayName.md`

- If the file doesn't exist, create it
- Read existing content
- **TODOs go in `## TODOs`** at the top of the note — never in project sections. If a `## TODOs` section already exists, append new items there.
- **Narrative and sessions go in `## [[Note Title]]` sections.** If a project section already exists, merge into it rather than creating a duplicate heading.
- New project categories get new `## [[Note Title]]` sections after TODOs but before `#daily`
- Keep `#daily` as the very last line

Present the final note to the user before writing. STOP and wait for confirmation before saving.

---

## Important

- Never modify the Templates/ folder.
- Quote all file paths — the vault path contains spaces and apostrophes.
- The config file is the skill's memory. Update it whenever the user makes a categorization decision so they're never asked twice about the same repo/subpath.
- If the scanners find no commits and no sessions, still run step 4 — the user may have had a non-coding day worth noting.
- Month folder names use zero-padded month number and full month name: `03-March`, `11-November`.
- Day names in filenames are full names: `Monday`, `Tuesday`, etc.
