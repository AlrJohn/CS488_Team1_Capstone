"""Remember the operator's verified color profile between touchscreen runs.

CS488 Capstone, Team 1.
"""

import json
from pathlib import Path
from uuid import uuid4
from vision_runtime import VISION_ROOT
from common.settings import Settings
from common.color_registry import color_id
from recipe_store import save_recipes


def load_profile(state_file):
    """Return a saved profile path, rejecting missing or invalid profile contents."""
    state_file = Path(state_file)
    if not state_file.exists():
        return None
    path = Path(json.loads(state_file.read_text(encoding="utf-8"))["color_profile"])
    Settings.from_dict(json.loads(path.read_text(encoding="utf-8")))
    return path


def use_profile(state_file, profile, *, recipe_file=None):
    """Validate before atomically replacing the local station selection."""
    profile = Path(profile).resolve()
    Settings.from_dict(json.loads(profile.read_text(encoding="utf-8")))
    path = Path(state_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    state["color_profile"] = str(profile)
    if recipe_file is not None:
        state["recipe_file"] = str(Path(recipe_file).resolve())
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary.replace(path)


def delete_color(profile, state_file, name, recipes):
    """Atomically select matching color/recipe snapshots after confirmed deletion."""
    name = color_id(name)
    data = json.loads(Path(profile).read_text(encoding="utf-8"))
    Settings.from_dict(data)
    if name not in data["colors"]:
        raise ValueError("That color is not registered.")
    if len(data["colors"]) <= 1:
        raise ValueError("Keep at least one registered color.")
    del data["colors"][name]
    data["color_removal"] = {"removed": name, "previous_profile": str(Path(profile).resolve())}
    Settings.from_dict(data)
    folder = Path(state_file).parent / "color-profiles"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ("colors-" + uuid4().hex + ".json")
    with target.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
    recipe_target = target.with_name(target.stem + "-recipes.json")
    updated = {
        title: {key: value for key, value in recipe.items() if color_id(key) != name}
        for title, recipe in recipes.items()
    }
    try:
        save_recipes(recipe_target, updated, tuple(data["colors"]))
        use_profile(state_file, target, recipe_file=recipe_target)
    except (OSError, ValueError):
        target.unlink(missing_ok=True)
        recipe_target.unlink(missing_ok=True)
        raise
    return target


def recipe_path(state_file, default):
    """Resolve the recipe snapshot selected alongside the active profile."""
    path = Path(state_file)
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return Path(state.get("recipe_file", default))
