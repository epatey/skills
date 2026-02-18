#!/usr/bin/env python3
"""
Recipe Normalizer — single-file mode for the normalize-recipe skill.

Usage:
    python normalize_recipes.py --file-path /path/to/recipe.md
    python normalize_recipes.py --file-path /path/to/recipe.md --offline
"""

import argparse
import json
import logging
import re
import sys
from pathlib import Path

from extractors import (
    extract_urls,
    fetch_recipe_from_url,
    fetch_recipe_from_wayback,
    parse_existing_markdown,
    detect_personal_notes,
    extract_images,
    normalize_fractions,
)

# Food-related keywords for non-recipe detection
FOOD_KEYWORDS = {
    "cook", "bake", "ingredient", "cup", "tablespoon", "teaspoon", "tbsp",
    "tsp", "oven", "recipe", "simmer", "sauté", "saute", "fry", "roast",
    "boil", "stir", "chop", "dice", "mince", "slice", "flour", "sugar",
    "butter", "salt", "pepper", "garlic", "onion", "chicken", "beef",
    "pork", "sauce", "broth", "oil", "vinegar", "cream", "cheese", "egg",
    "milk", "baking", "dough", "knead", "marinate", "grill", "broil",
    "whisk", "blend", "serve", "serving", "serves", "yield", "prep",
    "preheat", "degrees", "minutes", "paneer", "curry", "rice", "pasta",
    "noodle", "soup", "salad", "cake", "pie", "bread", "pizza",
}


def classify_file(content: str) -> str:
    """Classify content as link-only, partial, full, or non-recipe."""
    stripped = content.strip()
    text = re.sub(r"!\[[^\]]*\]\([^\)]+\)", "", stripped)
    text = re.sub(r"#\w+", "", text).strip()

    urls = extract_urls(content)
    lines = [l.strip() for l in text.split("\n") if l.strip()]

    content_lines = []
    for line in lines:
        if re.match(r"^https?://", line):
            continue
        if re.match(r"^\[.*\]\(https?://", line):
            continue
        if re.match(r"^(Clipped|Pasted) from", line, re.IGNORECASE):
            continue
        content_lines.append(line)

    lower_content = " ".join(content_lines).lower()
    has_food_keywords = any(kw in lower_content for kw in FOOD_KEYWORDS)

    if not has_food_keywords and not urls:
        if extract_images(content):
            return "link-only"
        return "non-recipe"

    if not content_lines or len(content_lines) <= 3:
        return "link-only"

    has_ingredients = any(
        re.match(r"^\s*[-•*]?\s*\d[\d/½¼¾⅓⅔⅛\s–-]*\s+\w", l) for l in content_lines
    )
    has_instructions = any(re.match(r"^\d+[\.\)]\s+", l) for l in content_lines)

    if has_ingredients and has_instructions:
        return "full"
    if has_ingredients or has_instructions or len(content_lines) > 10:
        return "partial"
    return "link-only"


def render_template(recipe: dict) -> str:
    """Render a recipe dict into plain markdown."""
    sections = []

    title = recipe.get("title", "")
    if title:
        sections.append(f"# {title}")

    source = recipe.get("source", "")
    if source:
        sections.append(f"Source: {source}")

    description = recipe.get("description", "").strip()
    if description:
        sections.append(description)

    ingredients = recipe.get("ingredients", [])
    if ingredients:
        lines = ["## Ingredients", ""]
        for ing in ingredients:
            ing = ing.strip()
            if ing.startswith("- "):
                lines.append(ing)
            elif ing.endswith(":"):
                lines.append(f"\n**{ing}**\n")
            else:
                lines.append(f"- {ing}")
        sections.append("\n".join(lines))

    instructions = recipe.get("instructions", [])
    if instructions:
        lines = ["## Instructions", ""]
        for i, step in enumerate(instructions, 1):
            step = re.sub(r"^\d+[\.\)]\s*", "", step.strip())
            if step:
                lines.append(f"{i}. {step}")
        sections.append("\n".join(lines))

    notes = recipe.get("notes", [])
    if notes:
        lines = ["## Notes", ""]
        for note in notes:
            lines.append(f"- {note}")
        sections.append("\n".join(lines))

    images = recipe.get("images", [])
    if images:
        lines = ["## Images", ""]
        for img in images:
            lines.append(img)
        sections.append("\n".join(lines))

    sections.append("#recipes")
    return "\n\n".join(sections) + "\n"


def process_file(filepath: Path, offline: bool = False) -> dict:
    """Process a single recipe file. Returns a result dict."""
    filename = filepath.name
    content = filepath.read_text(encoding="utf-8")

    classification = classify_file(content)
    if classification == "non-recipe":
        return {"status": "skipped", "reason": "Detected as non-recipe content"}

    urls = extract_urls(content)
    images = extract_images(content)
    personal_notes = detect_personal_notes(content)

    recipe = None
    method = "existing"

    if not offline and urls:
        for url in urls:
            recipe = fetch_recipe_from_url(url)
            if recipe:
                method = "url"
                diff_notes = detect_personal_notes(content, recipe)
                for note in diff_notes:
                    if note not in personal_notes:
                        personal_notes.append(note)
                break

        if not recipe:
            for url in urls:
                recipe = fetch_recipe_from_wayback(url)
                if recipe:
                    method = "wayback"
                    break

    if not recipe:
        recipe = parse_existing_markdown(content, filename)
        method = "existing"

    if not recipe.get("source") and urls:
        recipe["source"] = urls[0]

    if not recipe.get("title"):
        name = filename.rsplit(".", 1)[0]
        name = re.sub(r"\s*[-–|]\s+[\w\s&]+\.(com|org|net).*$", "", name, flags=re.IGNORECASE)
        name = re.sub(
            r"\s*[-–|]\s*(Recipe\s*)?("
            r"Allrecipes|Food Network|Bon Appétit|NYT Cooking|Epicurious|"
            r"Oh Sweet Basil|Zojirushi|Food & Wine|Our Salty Kitchen|"
            r"Girl Versus Dough|i am baker).*$",
            "", name, flags=re.IGNORECASE,
        )
        recipe["title"] = name.strip()

    recipe["notes"] = personal_notes
    recipe["images"] = images

    rendered = render_template(recipe)
    rendered = normalize_fractions(rendered)
    filepath.write_text(rendered, encoding="utf-8")

    result = {
        "status": "ok",
        "file": str(filepath),
        "classification": classification,
        "method": method,
        "title": recipe.get("title", ""),
        "ingredients_count": len(recipe.get("ingredients", [])),
        "instructions_count": len(recipe.get("instructions", [])),
        "notes_count": len(personal_notes),
        "images_count": len(images),
    }

    if not recipe.get("ingredients") and not recipe.get("instructions"):
        result["needs_review"] = True
        if images:
            result["review_reason"] = "Image only, no text content extracted"
        elif urls:
            result["review_reason"] = "URL present but no content extracted"
        else:
            result["review_reason"] = "No ingredients or instructions found"

    return result


def main():
    parser = argparse.ArgumentParser(description="Normalize a recipe markdown file")
    parser.add_argument("--file-path", required=True, help="Absolute path to the .md file")
    parser.add_argument("--offline", action="store_true", help="Skip URL fetching")
    args = parser.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")

    filepath = Path(args.file_path)
    if not filepath.exists():
        print(json.dumps({"status": "error", "reason": f"File not found: {filepath}"}))
        sys.exit(1)

    try:
        result = process_file(filepath, offline=args.offline)
    except Exception as e:
        result = {"status": "error", "reason": str(e)}

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
