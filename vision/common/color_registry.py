"""Keep color names and quantities consistent across calibration, counting and the UI.

CS488 Capstone, Team 1.
"""

import re

DEFAULT_COLORS = ("red", "green", "blue")
RESERVED_NAMES = {
    "unknown",
    "off",
    "none",
    "all",
    "total",
    "status",
    "collect",
    "fit",
    "verify",
    "save",
    "redo",
    "quit",
    "cancel",
}


def color_id(name):
    """Return a stable lowercase identifier for an operator-entered color name.

    Spaces become underscores so a name such as Light Blue has one saved identity.
    Reserved state names, punctuation and empty names raise ValueError. Display
    labels may change capitalization without creating a different color.
    """
    if not isinstance(name, str):
        raise ValueError("A color name must be text.")
    identifier = re.sub(r"\s+", "_", name.strip().lower())
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", identifier) or identifier in RESERVED_NAMES:
        raise ValueError(
            "Use a color name of 1–32 letters, numbers or spaces, starting with a letter."
        )
    return identifier


def color_names(names):
    """Validate an ordered registry, rejecting duplicate or empty definitions."""
    if isinstance(names, (str, bytes)):
        raise ValueError("Provide a list of registered color names.")
    try:
        result = tuple(color_id(name) for name in names)
    except TypeError as error:
        raise ValueError("Provide an iterable of registered color names.") from error
    if not result or len(set(result)) != len(result):
        raise ValueError("Register at least one color, without duplicate names.")
    return result


def display_name(name):
    """Use a readable label while keeping the underlying color identifier stable."""
    return color_id(name).replace("_", " ").title()


def quantities(values, names, *, positive=False):
    """Validate quantities against registered colors and fill omitted targets with zero.

    Booleans and numeric strings are rejected rather than silently converted.
    A registered color excluded from a recipe retains a zero target, allowing an
    unexpected can of that color to produce an over-target count.
    """
    registered = color_names(names)
    if not isinstance(values, dict):
        raise ValueError("Color quantities must be a mapping.")
    normalized = {}
    for name, amount in values.items():
        identifier = color_id(name)
        if identifier not in registered or identifier in normalized:
            raise ValueError("Quantity uses an unregistered or duplicate color: " + name)
        if type(amount) is not int or amount < 0:
            raise ValueError("Can quantities must be nonnegative whole numbers.")
        normalized[identifier] = amount
    result = {name: normalized.get(name, 0) for name in registered}
    if positive and not any(result.values()):
        raise ValueError("A recipe must contain at least one can.")
    return result


def inspection_result(expected, observed, *, ready, reviews=(), framing_warning=""):
    """Separate an incorrect quantity from matching counts that still need review."""
    names = tuple(dict.fromkeys([*expected, *observed]))
    if any(expected.get(name, 0) != observed.get(name, 0) for name in names):
        return "FAIL"
    return "PASS" if ready and not reviews and not framing_warning else "REVIEW"


def color_bgr(name, ranges=None):
    """Draw a registered color using its calibrated hue; unknown stays gray."""
    import cv2
    import numpy as np

    if name == "unknown":
        return (160, 160, 160)
    limits = (ranges or {}).get(name)
    defaults = {"red": 0, "green": 60, "blue": 120}
    hue = (
        (limits.get("hue") if isinstance(limits, dict) else limits.hue)
        if limits
        else defaults.get(name, 25)
    )
    pixel = np.uint8([[[hue, 210, 230]]])
    return tuple(int(value) for value in cv2.cvtColor(pixel, cv2.COLOR_HSV2BGR)[0, 0])
