"""
Recipe extraction helpers: URL extraction, recipe-scrapers wrapper,
Wayback Machine fallback, heuristic markdown parser, personal note detection.
"""

import re
import logging
from urllib.parse import urlparse

import requests
from recipe_scrapers import scrape_html
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# Timeout for HTTP requests
REQUEST_TIMEOUT = 15

# Patterns to strip from content (OneNote artifacts, web scrape noise)
ARTIFACT_PATTERNS = [
    r"Created with Microsoft Office OneNote \d{4}\s*",
    r"One place for all your notes and information\s*",
    r"Pasted from <[^>]+>\s*",
    r"Clipped from:.*\n?",
    r"Powered by Chicory\s*",
    r"Post a comment.*$",
    r"Submit Comment\s*",
    r"Copyright.*$",
    r"All rights reserved\..*$",
    r"Terms & Conditions\s*",
    r"About Us\s*",
    r"Contact U\s*",
    r"Privacy Policy\s*",
    r"Photo Gallery Cocktails\s*",
    r"Latest Recipes \d{4}\..*$",
    r"r Check this box to confirm you are not a robot\.\s*",
    r"Name: [_\*]\s*",
    r"Email: [_\*\\]\s*",
    r"Website:\s*",
    r"Rating:\s*",
    r"Comment \.\s*",
    r"O toodviva\.com\s*",
]

# Measurement words for ingredient detection
MEASUREMENT_WORDS = (
    r"cup|cups|tbsp|tsp|tablespoon|tablespoons|teaspoon|teaspoons|"
    r"lb|lbs|pound|pounds|oz|ounce|ounces|clove|cloves|can|cans|"
    r"bunch|pinch|dash|slice|slices|piece|pieces|"
    r"quart|gallon|pint|liter|ml|gram|grams|kg|"
    r"stick|sticks|head|heads|sprig|sprigs|"
    r"inch|inches|package|pkg"
)
MEASUREMENT_RE = re.compile(
    rf"^\s*[-•*]?\s*\d[\d/½¼¾⅓⅔⅛\s–-]*\s*({MEASUREMENT_WORDS})\b",
    re.IGNORECASE,
)
# Simpler: line starts with a quantity (even without units, like "4 green onions")
INGREDIENT_QUANTITY_RE = re.compile(
    r"^\s*[-•*]?\s*\d[\d/½¼¾⅓⅔⅛\s–-]*\s+\w",
    re.IGNORECASE,
)

# Section heading patterns
INGREDIENT_HEADING_RE = re.compile(
    r"^#+\s*ingredients|^\*\*ingredients", re.IGNORECASE
)
INSTRUCTION_HEADING_RE = re.compile(
    r"^#+\s*(instructions|directions|preparation|steps|method|procedure)"
    r"|^\*\*(instructions|directions|preparation|steps|method|procedure)\**:?\**\s*$",
    re.IGNORECASE,
)
NOTES_HEADING_RE = re.compile(r"^#+\s*notes", re.IGNORECASE)

# Personal note indicators
PERSONAL_NOTE_RE = re.compile(
    r"\bI\s+(prefer|made|usually|like|use|used|added|reduced|doubled|tried|found|think|would|recommend|substitute|"
    r"always|sometimes|never|often|tend|adjust|modified|changed|omit|skip|do|did|don't|didn't|noticed)\b"
    r"|\bWe\s+(used|made|prefer|like|usually|tried|always|found)\b"
    r"|\bMy\s+(version|note|adjustment|modification|family|favorite|preference)\b"
    r"|\bmy\s+note\b"
    r"|\bI've\b|\bI'm\b",
    re.IGNORECASE,
)

# URL patterns
URL_RE = re.compile(r"https?://[^\s\)<>\"]+")
MARKDOWN_LINK_RE = re.compile(r"\[([^\]]*)\]\((https?://[^\)]+)\)")

# Image patterns
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^\)]+)\)")


def extract_urls(content: str) -> list[str]:
    """Extract recipe URLs from markdown content, ignoring image URLs."""
    urls = []
    seen = set()

    # Collect image URLs to exclude
    image_urls = set()
    for match in IMAGE_RE.finditer(content):
        image_urls.add(match.group(2))

    # Markdown links
    for match in MARKDOWN_LINK_RE.finditer(content):
        url = match.group(2)
        if url not in seen and url not in image_urls:
            # Skip attachment/image URLs
            parsed = urlparse(url)
            if parsed.scheme in ("http", "https") and not _is_image_url(url):
                urls.append(url)
                seen.add(url)

    # Bare URLs not already captured
    for match in URL_RE.finditer(content):
        url = match.group(0).rstrip(".,;:)")
        if url not in seen and url not in image_urls:
            if not _is_image_url(url):
                urls.append(url)
                seen.add(url)

    return urls


def _is_image_url(url: str) -> bool:
    """Check if a URL points to an image or local attachment."""
    lower = url.lower()
    return (
        any(lower.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg"))
        or "attachments/" in lower
    )


def fetch_recipe_from_url(url: str) -> dict | None:
    """
    Fetch and parse a recipe from a live URL using recipe-scrapers.
    Returns a dict with title, ingredients, instructions, etc. or None on failure.
    """
    try:
        logger.info(f"Fetching URL: {url}")
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/120.0.0.0 Safari/537.36"
        }
        resp = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()

        scraper = scrape_html(html=resp.text, org_url=url)
        recipe = _scraper_to_dict(scraper)
        if recipe and (recipe.get("ingredients") or recipe.get("instructions")):
            recipe["source"] = url
            return recipe
        return None
    except Exception as e:
        logger.debug(f"Failed to fetch {url}: {e}")
        return None


def fetch_recipe_from_wayback(url: str) -> dict | None:
    """
    Try to fetch a recipe from the Wayback Machine.
    Uses the original URL as org_url for recipe-scrapers domain matching.
    """
    try:
        logger.info(f"Checking Wayback Machine for: {url}")
        api_url = f"https://archive.org/wayback/available?url={url}"
        resp = requests.get(api_url, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()

        snapshots = data.get("archived_snapshots", {})
        closest = snapshots.get("closest")
        if not closest or closest.get("status") != "200":
            return None

        wayback_url = closest["url"]
        logger.info(f"Found Wayback snapshot: {wayback_url}")

        # Fetch from Wayback but pass original URL to recipe-scrapers
        # so it matches the correct site scraper
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/120.0.0.0 Safari/537.36"
        }
        resp = requests.get(wayback_url, headers=headers, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()

        scraper = scrape_html(html=resp.text, org_url=url)
        recipe = _scraper_to_dict(scraper)
        if recipe and (recipe.get("ingredients") or recipe.get("instructions")):
            recipe["source"] = url
            return recipe
        return None
    except Exception as e:
        logger.debug(f"Wayback lookup failed for {url}: {e}")
        return None


def _scraper_to_dict(scraper) -> dict:
    """Convert a recipe-scrapers result to our standard dict format."""
    recipe = {}

    try:
        recipe["title"] = scraper.title() or ""
    except Exception:
        recipe["title"] = ""

    try:
        recipe["ingredients"] = scraper.ingredients() or []
    except Exception:
        recipe["ingredients"] = []

    try:
        raw = scraper.instructions()
        if raw:
            # Split on newlines, strip numbering
            lines = [line.strip() for line in raw.split("\n") if line.strip()]
            recipe["instructions"] = lines
        else:
            recipe["instructions"] = []
    except Exception:
        recipe["instructions"] = []

    try:
        recipe["prep_time"] = _format_time(scraper.prep_time())
    except Exception:
        recipe["prep_time"] = ""

    try:
        recipe["cook_time"] = _format_time(scraper.cook_time())
    except Exception:
        recipe["cook_time"] = ""

    try:
        recipe["total_time"] = _format_time(scraper.total_time())
    except Exception:
        recipe["total_time"] = ""

    try:
        servings = scraper.yields()
        recipe["servings"] = str(servings) if servings else ""
    except Exception:
        recipe["servings"] = ""

    try:
        recipe["description"] = scraper.description() or ""
    except Exception:
        recipe["description"] = ""

    try:
        recipe["image"] = scraper.image() or ""
    except Exception:
        recipe["image"] = ""

    return recipe


def _format_time(minutes) -> str:
    """Format minutes (int) into a readable string like '1 hr 30 min'."""
    if not minutes:
        return ""
    minutes = int(minutes)
    if minutes >= 60:
        hrs = minutes // 60
        mins = minutes % 60
        if mins:
            return f"{hrs} hr {mins} min"
        return f"{hrs} hr"
    return f"{minutes} min"


def parse_existing_markdown(content: str, filename: str = "") -> dict:
    """
    Heuristic parser: extract recipe data from markdown content when
    no URL-based extraction is possible.
    """
    # Strip artifacts first
    cleaned = _strip_artifacts(content)
    lines = cleaned.split("\n")

    title = _extract_title(lines, filename)
    ingredients, instructions, description = _extract_sections(lines)

    return {
        "title": title,
        "ingredients": ingredients,
        "instructions": instructions,
        "description": description,
        "prep_time": "",
        "cook_time": "",
        "total_time": "",
        "servings": _extract_servings(lines),
        "source": "",
    }


def _strip_artifacts(content: str) -> str:
    """Remove OneNote metadata, web scrape noise, and comment sections."""
    result = content

    # Strip YAML frontmatter if present (from previous normalization runs)
    if result.startswith("---\n"):
        end = result.find("\n---\n", 4)
        if end != -1:
            result = result[end + 5:]

    # Remove comment sections (blocks of dated user comments like in Mutter Paneer)
    # Pattern: date by Username followed by comment text and Response blocks
    result = re.sub(
        r"(?:^[A-Z][a-z]{2}\s+\d{1,2},\s+\d{4}\s+by\s+\w+.*?(?=\n[A-Z][a-z]{2}\s+\d{1,2},\s+\d{4}\s+by|\nClipped from|\n#|\Z))",
        "",
        result,
        flags=re.MULTILINE | re.DOTALL,
    )
    # Remove Response: blocks
    result = re.sub(r"^Response:.*?(?=\n[A-Z][a-z]{2}\s+\d{1,2}|\n\n|\Z)", "", result, flags=re.MULTILINE | re.DOTALL)

    # Remove free text before the first dated comment (orphaned comment fragments)
    # This handles cases like "have a noble mind..." text that precedes "Jul 28, 2015 by Ahmad"
    # Look for text blocks that end with a Response: line
    result = re.sub(
        r"^(?:(?![#!\[\-\d])[\w\s,.'\"]+\n)+Response:.*?$",
        "",
        result,
        flags=re.MULTILINE,
    )

    for pattern in ARTIFACT_PATTERNS:
        result = re.sub(pattern, "", result, flags=re.MULTILINE | re.IGNORECASE)

    # Remove "Clipped from:" lines (already captured URL separately)
    result = re.sub(r"^Clipped from:.*$", "", result, flags=re.MULTILINE)
    # Remove "Pasted from <...>" lines
    result = re.sub(r"^Pasted from\s*<.*>.*$", "", result, flags=re.MULTILINE)

    # Remove OneNote date/time headers like "Saturday, October 15, 2011\n3:10 PM"
    result = re.sub(
        r"^(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+"
        r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}\s*\n"
        r"\s*\d{1,2}:\d{2}\s*(?:AM|PM)\s*\n?",
        "",
        result,
        flags=re.MULTILINE,
    )

    # Remove HTML table wrappers but preserve content inside
    result = _unwrap_html_tables(result)

    # Remove Obsidian highlight markers (==text==)
    result = re.sub(r"==(.*?)==", r"\1", result)

    # Clean up excessive blank lines
    result = re.sub(r"\n{3,}", "\n\n", result)

    return result.strip()


def _unwrap_html_tables(content: str) -> str:
    """
    Extract content from HTML tables embedded in markdown.
    Handles the OneNote-style single-cell tables with <br> separated content,
    and plain markdown tables.
    """
    lines = content.split("\n")
    has_table = any(
        line.strip().startswith("|") and line.strip().endswith("|")
        for line in lines
    )
    if not has_table:
        return content

    result_lines = []
    for line in lines:
        stripped = line.strip()
        # Markdown table separator row
        if re.match(r"^\|[\s-]+\|$", stripped):
            continue
        # Empty table cell
        if re.match(r"^\|\s*\|$", stripped):
            continue
        # Table row with content
        if stripped.startswith("|") and stripped.endswith("|"):
            cell_content = stripped.strip("|").strip()
            if not cell_content:
                continue
            # If it has HTML tags, parse with BeautifulSoup
            if "<br>" in cell_content.lower() or "<b>" in cell_content.lower():
                soup = BeautifulSoup(cell_content, "html.parser")
                text = soup.get_text("\n")
                for subline in text.split("\n"):
                    subline = subline.strip()
                    if subline:
                        result_lines.append(subline)
            else:
                # Plain markdown table cell — just extract the text
                result_lines.append(cell_content)
            continue
        result_lines.append(line)
    return "\n".join(result_lines)


def _title_from_filename(filename: str) -> str:
    """Derive a clean title from a filename."""
    name = filename.rsplit(".", 1)[0]  # Remove .md
    # Clean up common suffixes from web clip titles
    name = re.sub(r"\s*[-–|]\s*(Recipe\s*)?[\w\s&]+\.(com|org|net).*$", "", name, flags=re.IGNORECASE)
    name = re.sub(
        r"\s*[-–|]\s*(Recipe\s*)?("
        r"Allrecipes|Food Network|Bon Appétit|NYT Cooking|Epicurious|"
        r"Oh Sweet Basil|Zojirushi|Food & Wine|Our Salty Kitchen|"
        r"Girl Versus Dough|i am baker).*$",
        "",
        name,
        flags=re.IGNORECASE,
    )
    return name.strip()


# Words that indicate a section heading, not a title
_SECTION_KEYWORDS = {
    "ingredients", "ingredient", "instructions", "directions", "preparation",
    "steps", "method", "procedure", "notes", "sauce", "dressing", "topping",
    "marinade", "glaze", "filling", "garnish", "yield", "serves",
}


def _is_title_candidate(stripped: str) -> bool:
    """Check if a line could be a recipe title."""
    if not stripped or len(stripped) >= 100:
        return False
    # Skip lines that are clearly not titles
    if stripped.startswith("![") or stripped.startswith("---"):
        return False
    if stripped.startswith("http") or stripped.startswith("["):
        return False
    if stripped.startswith("Clipped from") or stripped.startswith("Pasted from"):
        return False
    if stripped.startswith("|"):
        return False
    if stripped.startswith("-") or stripped.startswith("•") or stripped.startswith("*") and not stripped.startswith("**"):
        return False
    if re.match(r"^_.*_$", stripped):
        return False
    # Skip section headings, ingredient lines, numbered steps
    clean = stripped.strip("*").strip().lower().rstrip(":")
    if clean in _SECTION_KEYWORDS:
        return False
    if INGREDIENT_HEADING_RE.match(stripped) or INSTRUCTION_HEADING_RE.match(stripped):
        return False
    if MEASUREMENT_RE.match(stripped) or INGREDIENT_QUANTITY_RE.match(stripped):
        return False
    if re.match(r"^\d+[\.\)]\s+", stripped):
        return False
    return True


def _extract_title(lines: list[str], filename: str) -> str:
    """Extract title from content or filename."""
    # Priority 1: Markdown heading
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("# "):
            title = stripped.lstrip("# ").strip()
            if _is_title_candidate(title):
                return title

    # Priority 2: First plain text line that looks like a title
    # (before any ingredients, instructions, or section headings)
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        # Stop looking if we've reached recipe content
        if stripped.startswith("-") or stripped.startswith("•"):
            break
        if MEASUREMENT_RE.match(stripped) or re.match(r"^\d+[\.\)]\s+", stripped):
            break
        if INGREDIENT_HEADING_RE.match(stripped) or INSTRUCTION_HEADING_RE.match(stripped):
            break
        # Plain text line (no formatting) that's a title candidate
        if not stripped.startswith("**") and not stripped.startswith("#") and _is_title_candidate(stripped):
            return stripped.strip()

    # Priority 3: Bold title like **Chinese Recipe : Garlic Chicken**
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("**") and stripped.endswith("**") and _is_title_candidate(stripped):
            return stripped.strip("*").strip()

    # Fall back to filename
    if filename:
        return _title_from_filename(filename)

    return ""


def _extract_sections(lines: list[str]) -> tuple[list[str], list[str], str]:
    """
    Extract ingredients, instructions, and description from markdown lines.
    Returns (ingredients, instructions, description).
    """
    ingredients = []
    instructions = []
    description = ""

    # First try: look for explicit section headings
    current_section = None
    section_lines: dict[str, list[str]] = {"ingredients": [], "instructions": [], "description": [], "other": []}

    for line in lines:
        stripped = line.strip()

        # Skip images, tags, empty lines for section detection
        if not stripped or stripped.startswith("![") or stripped == "#recipes":
            continue

        if INGREDIENT_HEADING_RE.match(stripped):
            current_section = "ingredients"
            continue
        if INSTRUCTION_HEADING_RE.match(stripped):
            current_section = "instructions"
            continue
        if NOTES_HEADING_RE.match(stripped):
            current_section = "notes"
            continue
        # Generic heading — could be sub-section like "Sauce:" within ingredients
        if stripped.startswith("**") and stripped.endswith(":**"):
            if current_section == "ingredients":
                section_lines["ingredients"].append(stripped.strip("*").strip())
            continue
        if stripped.startswith("**") and stripped.endswith("**") and len(stripped) < 50:
            continue
        if re.match(r"^#{2,}\s+", stripped):
            current_section = "other"
            continue

        # Auto-detect instructions: numbered lines while in ingredients section
        if current_section == "ingredients" and re.match(r"^\d+[\.\)]\s+", stripped):
            current_section = "instructions"

        if current_section:
            section_lines[current_section].append(stripped)

    if section_lines["ingredients"] or section_lines["instructions"]:
        ingredients = _clean_ingredients(section_lines["ingredients"])
        instructions = _clean_instructions(section_lines["instructions"])
        return ingredients, instructions, description

    # Second try: heuristic detection without explicit headings
    ingredient_lines = []
    instruction_lines = []
    other_lines = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("![") or stripped == "#recipes":
            continue
        if stripped.startswith("|") or stripped.startswith("---"):
            continue

        # Numbered step → instruction
        if re.match(r"^\d+[\.\)]\s+", stripped):
            instruction_lines.append(stripped)
        # Measurement-based ingredient line
        elif MEASUREMENT_RE.match(stripped) or (
            INGREDIENT_QUANTITY_RE.match(stripped) and not re.match(r"^\d+[\.\)]\s+", stripped)
        ):
            ingredient_lines.append(stripped)
        # Bullet point that looks like an ingredient
        elif re.match(r"^\s*[-•*]\s+", stripped) and _looks_like_ingredient(stripped):
            ingredient_lines.append(stripped)
        # "Step N" prefix
        elif re.match(r"^Step\s+\d+", stripped, re.IGNORECASE):
            # Remove "Step N" prefix and add to instructions
            cleaned = re.sub(r"^Step\s+\d+\s*", "", stripped, flags=re.IGNORECASE).strip()
            if cleaned:
                instruction_lines.append(cleaned)
        else:
            other_lines.append(stripped)

    ingredients = _clean_ingredients(ingredient_lines)
    instructions = _clean_instructions(instruction_lines)

    # If we got ingredients but no instructions, check if "other" lines are instructions
    # (long paragraphs describing cooking steps)
    if ingredients and not instructions:
        for line in other_lines:
            if len(line) > 60 and any(
                word in line.lower()
                for word in ("cook", "bake", "heat", "stir", "add", "mix", "combine", "place", "pour")
            ):
                instructions.append(line)

    # Description: first substantial line that isn't ingredient/instruction
    for line in other_lines:
        if len(line) > 20 and not _looks_like_ingredient(line):
            description = line
            break

    return ingredients, instructions, description


def _looks_like_ingredient(line: str) -> bool:
    """Check if a line looks like an ingredient."""
    stripped = line.strip().lstrip("-•* ").strip()
    # Has a measurement
    if MEASUREMENT_RE.match(stripped) or INGREDIENT_QUANTITY_RE.match(stripped):
        return True
    # Common ingredient words
    ingredient_words = (
        "salt", "pepper", "sugar", "flour", "butter", "oil", "garlic",
        "onion", "chicken", "beef", "pork", "water", "milk", "cream",
        "cheese", "egg", "eggs", "vinegar", "sauce", "broth", "stock",
        "rice", "pasta", "bread", "lemon", "lime", "tomato", "cilantro",
        "parsley", "basil", "oregano", "cumin", "paprika", "ginger",
    )
    lower = stripped.lower()
    return any(word in lower for word in ingredient_words) and len(stripped) < 100


def _clean_ingredients(lines: list[str]) -> list[str]:
    """Clean up ingredient lines into a consistent format."""
    result = []
    for line in lines:
        cleaned = line.strip()
        # Remove bullet markers, normalize
        cleaned = re.sub(r"^[-•*]\s+", "", cleaned)
        # Remove personal notes in parentheses (they'll be captured separately)
        # But keep cooking notes like "(about 1 lb.)"
        if cleaned:
            result.append(cleaned)
    return result


def _clean_instructions(lines: list[str]) -> list[str]:
    """Clean up instruction lines."""
    result = []
    for line in lines:
        cleaned = line.strip()
        # Remove numbering
        cleaned = re.sub(r"^\d+[\.\)]\s+", "", cleaned)
        cleaned = re.sub(r"^Step\s+\d+\s*", "", cleaned, flags=re.IGNORECASE).strip()
        # Remove stray bold markers
        cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
        if cleaned:
            result.append(cleaned)
    return result


def _extract_servings(lines: list[str]) -> str:
    """Try to extract servings from content."""
    for line in lines:
        stripped = line.strip()
        # Look for explicit servings patterns (not "Serve over rice")
        # Must be near start of line or after a heading/label
        match = re.match(
            r"^(?:_?Serves?\s+(\d+[\s\w-]*?)_?\.?\s*$)",
            stripped,
            re.IGNORECASE,
        )
        if match:
            return match.group(1).strip()
        match = re.search(
            r"(?:servings?|yield|yields?|makes?)\s*:?\s*(\d+[\s\w-]*)",
            stripped,
            re.IGNORECASE,
        )
        if match:
            return match.group(1).strip()
        # "Yield: Serves 2" at beginning of line
        match = re.match(r"^Yield:\s*Serves?\s+(\w+)", stripped, re.IGNORECASE)
        if match:
            return match.group(1).strip()
        # "Makes about 24 cookies" standalone pattern
        match = re.match(r"^Makes?\s+(?:about\s+)?(\d+\s+\w+)", stripped, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return ""


def detect_personal_notes(content: str, fetched: dict | None = None) -> list[str]:
    """
    Detect personal annotations in the original content.
    Returns a list of note strings.
    """
    notes = []
    lines = content.split("\n")

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        # Check for parenthetical personal notes within ingredient lines
        paren_notes = re.findall(r"\(([^)]+)\)", stripped)
        found_paren_note = False
        for note in paren_notes:
            if PERSONAL_NOTE_RE.search(note):
                notes.append(note.strip())
                found_paren_note = True

        # If we already extracted a parenthetical note from this line, skip the whole-line check
        if found_paren_note:
            continue

        # Check for standalone personal note lines
        if PERSONAL_NOTE_RE.search(stripped):
            # Don't capture if it's clearly a comment from another person
            if re.match(r"^Response:", stripped):
                continue
            if re.match(r"^[A-Z][a-z]{2}\s+\d{1,2},\s+\d{4}\s+by\b", stripped):
                continue
            if re.match(r"^(Hi|Hello),?\s", stripped):
                continue
            # Only capture if it's not a section heading or metadata
            if not stripped.startswith("#") and not stripped.startswith("!["):
                # Check it's not web scrape comment noise
                if re.search(r"\b(stars?|website|feedback|hubby|recepie|moghlai|persom)\b", stripped, re.IGNORECASE):
                    continue
                # Skip lines that look like third-party recipe site comments
                if re.search(r"\b(your (website|recipes?)|dear hubby|my sister)\b", stripped, re.IGNORECASE):
                    continue
                notes.append(stripped)

    # Diff-based detection when we have fetched data
    if fetched and fetched.get("ingredients"):
        fetched_lower = {ing.lower() for ing in fetched["ingredients"]}
        for line in lines:
            stripped = line.strip().lstrip("-•* ")
            if stripped and PERSONAL_NOTE_RE.search(stripped):
                if stripped.lower() not in fetched_lower and stripped not in notes:
                    # Additional personal note not in fetched recipe
                    if len(stripped) < 200:  # Avoid capturing big chunks
                        notes.append(stripped)

    # Deduplicate while preserving order
    seen = set()
    unique_notes = []
    for note in notes:
        if note not in seen:
            seen.add(note)
            unique_notes.append(note)

    return unique_notes


def extract_images(content: str) -> list[str]:
    """Extract markdown image references from content."""
    images = []
    for match in IMAGE_RE.finditer(content):
        full_match = match.group(0)
        images.append(full_match)
    return images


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
    r'(?<!\w)(' + '|'.join(re.escape(k) for k in sorted(_FRACTION_MAP, key=len, reverse=True)) + r')(?!\w)'
)


def normalize_fractions(text: str) -> str:
    """Replace multi-codepoint fractions (e.g. 1/2) with single Unicode codepoints (e.g. ½).

    Skips URL lines (Source: or http) to avoid corrupting links.
    """
    lines = text.split("\n")
    result = []
    for line in lines:
        if "http://" in line or "https://" in line or line.strip().startswith("Source:"):
            result.append(line)
        else:
            result.append(_FRACTION_RE.sub(lambda m: _FRACTION_MAP[m.group(1)], line))
    return "\n".join(result)
