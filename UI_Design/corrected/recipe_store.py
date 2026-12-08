"""Keep custom touchscreen recipes separate from station calibration files.

CS488 Capstone, Team 1.
"""

import json
from pathlib import Path

# Import through the shared adapter so launching from any folder works.
from vision_runtime import display_colors
from common.color_registry import quantities, DEFAULT_COLORS, color_id


def validate_recipe(recipe, colors=DEFAULT_COLORS, *, allow_empty=False):
    """Validate registered quantities and return the labels shown on the screen.

    Missing registered colors become zero. They remain detectable, so a can
    excluded from this recipe still appears as an unexpected color at Finish.
    Unknown names and negative, fractional or boolean quantities are rejected.
    """
    return display_colors(quantities(recipe, colors, positive=not allow_empty))


def load_recipes(path, default, colors=DEFAULT_COLORS):
    """Migrate legacy recipes; a saved catalog owns edits/deletions of Station Recipe."""
    path = Path(path)
    if path.is_file():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("schema_version") == 2 and isinstance(saved.get("recipes"), dict):
            return {
                name: compatible_recipe(recipe, colors, allow_empty=True)
                for name, recipe in saved["recipes"].items()
            }
        recipes = {"Station Recipe": compatible_recipe(default, colors)}
        for name, recipe in saved.items():
            if name != "Station Recipe":
                recipes[name] = compatible_recipe(recipe, colors)
        return recipes
    return {"Station Recipe": compatible_recipe(default, colors)}


def save_recipes(path, recipes, colors=DEFAULT_COLORS):
    """Replace the local recipe file only after the new contents are complete."""
    saved = {
        name: validate_recipe(recipe, colors, allow_empty=True) for name, recipe in recipes.items()
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps({"schema_version": 2, "recipes": saved}, indent=2), encoding="utf-8"
    )
    temporary.replace(path)


def compatible_recipe(recipe, colors, *, allow_empty=False):
    """Drop obsolete zero targets while rejecting missing colors still required by a recipe."""
    filtered = {
        name: amount
        for name, amount in recipe.items()
        if color_id(name) in colors or type(amount) is not int or amount != 0
    }
    return validate_recipe(filtered, colors, allow_empty=allow_empty)
