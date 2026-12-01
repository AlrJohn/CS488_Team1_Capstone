"""Remember the operator's verified color profile between touchscreen runs.

CS488 Capstone, Team 1.
"""

import json
from pathlib import Path
from vision_runtime import VISION_ROOT
from common.settings import Settings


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
