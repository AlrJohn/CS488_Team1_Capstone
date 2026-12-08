"""Remember the operator's verified color profile between touchscreen runs.

CS488 Capstone, Team 1.
"""

import json
from pathlib import Path
from uuid import uuid4
from vision_runtime import VISION_ROOT
from common.settings import Settings
from common.color_registry import color_id, display_name


def load_profile(state_file):
    """Return a saved profile path, rejecting missing or invalid profile contents."""
    state_file = Path(state_file)
    if not state_file.exists():
        return None
    path = Path(json.loads(state_file.read_text(encoding="utf-8"))["color_profile"])
    Settings.from_dict(json.loads(path.read_text(encoding="utf-8")))
    return path


def use_profile(state_file, profile):
    """Validate before atomically replacing the local station selection."""
    profile = Path(profile).resolve()
    Settings.from_dict(json.loads(profile.read_text(encoding="utf-8")))
    path = Path(state_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"color_profile": str(profile)}, indent=2), encoding="utf-8")
    temporary.replace(path)


def delete_color(profile, state_file, name, recipes):
    """Select a new profile without an unused color, preserving the original profile."""
    name = color_id(name)
    data = json.loads(Path(profile).read_text(encoding="utf-8"))
    Settings.from_dict(data)
    if name not in data["colors"]:
        raise ValueError("That color is not registered.")
    if len(data["colors"]) <= 1:
        raise ValueError("Keep at least one registered color.")
    used_by = [
        title
        for title, recipe in recipes.items()
        if any(color_id(key) == name and amount > 0 for key, amount in recipe.items())
    ]
    if used_by:
        raise ValueError(
            display_name(name) + " is still required by saved recipes: " + ", ".join(used_by)
        )
    del data["colors"][name]
    data["color_removal"] = {"removed": name, "previous_profile": str(Path(profile).resolve())}
    Settings.from_dict(data)
    folder = Path(state_file).parent / "color-profiles"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ("colors-" + uuid4().hex + ".json")
    with target.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
    try:
        use_profile(state_file, target)
    except (OSError, ValueError):
        target.unlink(missing_ok=True)
        raise
    return target
