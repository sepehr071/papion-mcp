"""Papion public catalog pages and Schema.org recipe records."""

import html
import json
import math
import re
from typing import Annotated
from urllib.parse import quote, unquote

from pydantic import Field

from .http import SITE, ApiError, fetch
from .registry import tool

DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
KEY = r"[1-9][0-9]{0,9}/[^/\\?#%\x00-\x1f]{1,250}"


def clean(value):
    return " ".join(html.unescape(str(value)).translate(DIGITS).split())


def rating_5(rating):
    """Scale optional Schema.org ratings, omitting invalid values."""
    if not isinstance(rating, dict) or type(rating.get("ratingValue")) not in (str, int, float):
        return None
    if type(rating.get("bestRating", 5)) not in (str, int, float):
        return None
    try:
        value = float(rating["ratingValue"])
        maximum = float(rating.get("bestRating", 5))
    except (TypeError, ValueError, OverflowError):
        return None
    if not (math.isfinite(maximum) and maximum > 0 and 0 <= value <= maximum):
        return None
    return round(value / maximum * 5, 2)


def path(key):
    if not re.fullmatch(KEY, key) or key.split("/")[1].strip() in {"", ".", ".."}:
        raise ApiError("Use the complete ID/slug key from the listing.")
    return quote(key, safe="/")


def canonical(page):
    match = re.search(r'<link rel="canonical" href="([^"]+)"', page)
    return unquote(html.unescape(match[1])) if match else None


def categories(page):
    items = {}
    for tag in re.findall(r"<a\b[^>]*>", page):
        link = re.search(r'href="https://sarashpazpapion\.com/category/([^"]+)"', tag)
        name = re.search(r'title="([^"]+)"', tag)
        if link and name:
            key = unquote(link[1])
            if re.fullmatch(KEY, key):
                items[key] = {"category_key": key, "title": clean(name[1])}
    return list(items.values())


def recipes(page, limit):
    rows = []
    for link, title in re.findall(
        r'<a class="recipe-link"\s+href="https://sarashpazpapion\.com/recipe/([^"]+)">\s*<h3[^>]*>([^<]+)</h3>', page
    ):
        key = unquote(link)
        if re.fullmatch(KEY, key):
            rows.append({"recipe_key": key, "title": clean(title), "url": f"{SITE}/recipe/{path(key)}"})
    if not rows and "یافت نشد" not in page and "recipe-link" in page:
        raise ApiError("Papion recipe links changed format.")
    return rows[:limit]


@tool("Search Persian recipes")
async def pp_search(
    query: Annotated[str, Field(min_length=1, max_length=80, description="Dish or ingredient, e.g. مرغ.")],
    limit: Annotated[int, Field(ge=1, le=12)] = 8,
):
    """Search the Papion website for up to twelve recipes and return keys for pp_recipe."""
    if not query.strip():
        raise ApiError("Enter a dish or ingredient.")
    page = await fetch(f"{SITE}/search", {"target": "recipe", "phrase": query.strip()}, html=True)
    rows = recipes(page, limit)
    if not rows and "یافت نشد" not in page:
        raise ApiError("Papion did not return a search page.")
    return {"recipes": rows}


@tool("Recipe categories")
async def pp_categories():
    """List Papion recipe sections with category keys for pp_browse."""
    rows = categories(await fetch(f"{SITE}/categories/دسته-بندی-ها", html=True))
    if not rows:
        raise ApiError("Papion did not return category links.")
    return {"categories": rows}


@tool("Browse a recipe section")
async def pp_browse(
    category_key: Annotated[
        str, Field(max_length=261, description="Complete category_key from pp_categories, e.g. 49/پای-تارت.")
    ],
    page: Annotated[int, Field(ge=1, le=500)] = 1,
    limit: Annotated[int, Field(ge=1, le=20)] = 20,
):
    """Browse one category page and discover subcategories and recipe keys."""
    data = await fetch(f"{SITE}/category/{path(category_key)}", {"page": page if page > 1 else None}, html=True)
    children = [x for x in categories(data) if x["category_key"] != category_key]
    rows = recipes(data, limit)
    expected = f"{SITE}/category/{category_key}" + (f"?page={page}" if page > 1 else "")
    actual = canonical(data)
    if not actual and children and not rows and page == 1:
        # Parent directories omit the canonical link. Their title may contain a standalone conjunction.
        title = re.search(r'<meta property="og:title" content="([^"]+)"', data)
        if not title or clean(title[1]).replace(" و ", " ").replace(" ", "-") != category_key.split("/")[1]:
            raise ApiError("Papion did not identify this parent category.")
    elif actual != expected:
        raise ApiError("Papion did not return this category and page.")
    if not children and not rows and "یافت نشد" not in data:
        raise ApiError("Papion did not return category contents.")
    return {"page": page, "categories": children, "recipes": rows}


@tool("Ingredients and cooking steps")
async def pp_recipe(
    recipe_key: Annotated[
        str, Field(max_length=261, description="Complete recipe_key from search or browse, e.g. 516/خوراک-مرغ.")
    ],
):
    """Get ingredients, original servings, cooking times, rating and ordered instructions."""
    url = f"{SITE}/recipe/{path(recipe_key)}"
    page = await fetch(url, html=True)
    if canonical(page) != f"{SITE}/recipe/{recipe_key}":
        raise ApiError("Papion did not return this recipe. Use the complete key from pp_search.")
    for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("@type") != "Recipe":
            continue
        rating = row.get("aggregateRating")
        if not isinstance(rating, dict):
            rating = {}
        steps = row.get("recipeInstructions") or []
        ingredients = row.get("recipeIngredient") or []
        if not isinstance(steps, list) or not isinstance(ingredients, list) or not steps or not ingredients:
            raise ApiError("Recipe is missing ingredients or instructions.")
        return {
            "title": clean(row["name"]),
            "url": url,
            "category": row.get("recipeCategory"),
            "servings": clean(row.get("recipeYield") or ""),
            "prep_time": row.get("prepTime"),
            "cook_time": row.get("cookTime"),
            "total_time": row.get("totalTime"),
            "rating_5": rating_5(rating),
            "reviews": rating.get("reviewCount"),
            "ingredients": [clean(i) for i in ingredients],
            "steps": [clean(s.get("text", "") if isinstance(s, dict) else s) for s in steps],
        }
    raise ApiError("Recipe unavailable. Check the key with pp_search.")
