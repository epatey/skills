---
name: normalize-recipe
description: Normalize a recipe markdown file into a consistent format with title, source URL, ingredients, instructions, notes, and images. Fetches missing content from URLs using recipe-scrapers.
---

# Normalize Recipe

Normalize the recipe markdown file at `$ARGUMENTS` into a consistent format.

## Process

1. **Activate the virtual environment and run the normalizer**:

   ```
   source "$SKILL_DIR/scripts/.venv/bin/activate" && python "$SKILL_DIR/scripts/normalize_recipes.py" --file-path "$ARGUMENTS"
   ```

2. **Read the processed file** to verify the output looks correct.

3. **Report what happened**: Tell the user the result — whether content was fetched from URL, parsed from existing markdown, or flagged for review.

## Expected Output Format

The normalized file should look like:

```markdown
# Recipe Title

Source: https://example.com/recipe

Description if available.

## Ingredients

- ingredient 1
- ingredient 2

## Instructions

1. Step one.
2. Step two.

## Notes

- Personal annotations preserved here.

## Images

![](image.jpeg)

#recipes
```

- Sections with no content are omitted (no empty headings).
- `#recipes` tag is always present at the end.
- Source line only appears if a URL was found.
- Personal notes (first-person annotations like "I prefer...", "We used...") are moved to the Notes section.
