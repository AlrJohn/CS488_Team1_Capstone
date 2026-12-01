"""New label colors must remain intact through masks, picks, defects and saved recipes.

CS488 Capstone, Team 1.
"""

from copy import deepcopy
import json
from pathlib import Path
import sys

import cv2
import numpy as np
import pytest

VISION = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(VISION), str(VISION / "pi")]
from common.color_registry import (
    color_id,
    color_names,
    display_name,
    quantities,
    inspection_result,
    color_bgr,
)
from common.settings import Settings
from common.color_analysis import sample_colors
from common.color_calibration import CalibrationPolicy, Verification, fit_profile, save_profile
from common.pack_ledger import PackLedger
from common.pack_crossing import RoiCounter, left_defect_boundary
from common.instance_memory import InstanceMemory
from common.geometry import Boxes
from yardspi.pipeline import Pipeline
from yardspi.calibration import CalibrationSession
from stack_lights import StackLights, OUTPUT_PINS


@pytest.fixture
def four_colors():
    """Add an orange test hue in the gap between the current red and green ranges."""
    base = json.loads((VISION / "configs/colors.json").read_text())
    base["colors"]["orange"] = dict(hue=25, tolerance=7, saturation_min=100, value_min=25)
    return base


@pytest.mark.parametrize("bad", ["", "unknown", "fit", "1can", "blue!", "a" * 33, None])
def test_reject_invalid_or_reserved_names(bad):
    """Keep color identifiers distinct from calibration and runtime state names."""
    with pytest.raises(ValueError):
        color_id(bad)


def test_registry_normalization_validation_and_final_result():
    """Reject silently coerced quantities and detect unexpected registered cans."""
    assert color_id(" Light Blue ") == "light_blue"
    assert display_name("light_blue") == "Light Blue"
    for names in ([], "red", ["Blue", "blue"]):
        with pytest.raises(ValueError):
            color_names(names)
    for values in ({"red": True}, {"red": -1}, {"red": "2"}, {"pink": 1}, {}, {"Red": 1, "red": 1}):
        with pytest.raises(ValueError):
            quantities(values, ("red", "orange"), positive=True)
    assert quantities({"Orange": 2}, ("red", "orange")) == {"red": 0, "orange": 2}
    assert inspection_result({"red": 1}, {"red": 1, "orange": 1}, ready=True) == "FAIL"
    assert inspection_result({"red": 1}, {"red": 1}, ready=False) == "REVIEW"
    assert inspection_result({"red": 1}, {"red": 1}, ready=True, reviews=["check"]) == "REVIEW"
    assert inspection_result({"red": 1}, {"red": 1}, ready=True) == "PASS"
    assert color_bgr("unknown") == (160, 160, 160)


def test_mask_color_and_instance_confirmation_include_new_name(four_colors):
    """Two actual orange observations confirm one physical instance, not an RGB alias."""
    settings = Settings.from_dict(four_colors)
    frame = cv2.cvtColor(np.full((100, 160, 3), (25, 230, 180), np.uint8), cv2.COLOR_HSV2BGR)
    mask = np.zeros((1, 100, 160), np.uint8)
    mask[:, 20:80, 50:110] = 1
    labels, details = sample_colors(frame, mask, settings, interior=True)
    assert labels == ["orange"]
    assert color_bgr("orange", settings.colors) != color_bgr("red")
    memory = InstanceMemory(colors=settings.colors)
    # A repeated track remains one identity after the two-observation threshold.
    boxes = Boxes([[50, 20, 110, 80, 0.95, 0]], frame.shape[:2])
    from common.observer import RoiObserver, TRACKER

    observer = RoiObserver(TRACKER, colors=settings.colors)
    _, first = observer.update(boxes, labels, 0.0)
    assert not first
    _, second = observer.update(boxes, labels, 0.03)
    assert next(iter(second.values()))["color"] == "orange"


def test_new_color_ledger_defect_undo_zero_target_and_reset(four_colors):
    """Count and subtract the new color without changing its recipe or losing history."""
    ledger = PackLedger({"orange": 2}, colors=four_colors["colors"])
    ledger.apply("pick", {"orange": 2}, 1, 0)
    assert ledger.snapshot()["ready"]
    ledger.apply("defect", {"orange": 1}, -1, 0.5)
    assert ledger.counts["orange"] == 1
    ledger.undo(0.6)
    assert ledger.counts["orange"] == 2
    ledger.apply("unexpected", {"blue": 1}, 1, 0.7)
    assert ledger.snapshot()["status"] == "OVER TARGET"
    ledger.new_box(1)
    assert not any(ledger.counts.values())
    assert ledger.recipe["orange"] == 2


def test_yellow_label_sides_and_indicator_are_separate():
    """Recognize Jonathan's first additional label color around a white front label."""
    base = json.loads((VISION / "configs/colors.json").read_text())
    base["colors"]["yellow"] = dict(hue=30, tolerance=8, saturation_min=100, value_min=25)
    settings = Settings.from_dict(base)
    hsv = np.full((140, 160, 3), (0, 0, 220), np.uint8)
    hsv[20:120, 41:43] = (30, 230, 180)
    hsv[20:120, 117:119] = (30, 230, 180)
    frame = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    mask = np.zeros((1, 140, 160), np.uint8)
    mask[:, 20:120, 40:120] = 1
    labels, evidence = sample_colors(frame, mask, settings, interior=True)
    assert labels == ["yellow"]
    assert evidence[0]["sampling_method"] == "side_bands"
    ledger = PackLedger({"yellow": 1}, colors=settings.colors)
    ledger.apply("yellow-pick", {"yellow": 1}, 1, 0)
    from stack_lights import status_color

    assert status_color(ledger.snapshot()) == "green"


def test_clear_roi_retires_lost_instances_before_the_next_pick():
    """A cleared pickup area lets a later can receive a new physical identity."""
    from common.observer import RoiObserver, TRACKER

    observer = RoiObserver(TRACKER, colors=("yellow",))
    boxes = Boxes([[50, 20, 110, 80, 0.95, 0]], (100, 160))
    first, _ = observer.update(boxes, ["yellow"], 0)
    identity = first[0]["track_id"]
    empty = Boxes([], (100, 160))
    for now in (0.1, 0.3, 0.5):
        observer.update(empty, [], now)
    assert observer.memory.instances[identity].retired
    later, _ = observer.update(boxes, ["yellow"], 0.6)
    assert later[0]["track_id"] != identity


def test_new_color_profile_requires_fresh_verification_of_every_color(tmp_path):
    """Fit a genuinely new hue from samples, verify it, save and reload the profile."""
    base = json.loads((VISION / "configs/colors.json").read_text())
    policy = CalibrationPolicy.load(VISION / "configs/calibration.json")
    session = CalibrationSession(base, policy)
    session.register_color("Orange")
    assert session.target == "orange" and not session.can_save()
    with pytest.raises(ValueError):
        session.register_color("Orange")
    for name in session.colors:
        hue = base["colors"].get(name, {"hue": 25})["hue"]
        session.seeds[name] = {"hue": hue}
        session.samples[name] = [
            np.full((80, 3), (hue, 220, 180), np.uint8) for _ in range(policy.collection_frames)
        ]
    session.action("fit", 0)
    assert "orange" in session.settings.colors
    assert not session.can_save()
    with pytest.raises(ValueError):
        session.action("save", 0)
    for name in session.colors:
        session.action(name, 0)
        session.action("verify", 0)
        for index in range(policy.verification_frames):
            session.observe(
                np.zeros((5, 5, 3), np.uint8), np.ones((5, 5), np.uint8), name, index * 0.2
            )
    assert session.can_save()
    path = save_profile(tmp_path, session.profile, session.verification, {})
    assert "orange" in Settings.from_dict(json.loads(path.read_text())).colors
    session.action("redo", 8)
    assert not session.can_save() and not session.verification


def test_alarm_pulse_hold_repeat_silence_reset_and_close():
    """FAIL pulses once, stays red during pause, and ends sound without stopping frames."""

    class Output:
        """Record all four logical output states without physical relays."""

        def __init__(self):
            """Start with an empty write log."""
            self.writes = []
            self.closed = False

        def write(self, color, buzzer=False):
            """Retain simultaneous light and buzzer requests."""
            self.writes.append((color, buzzer))

        def close(self):
            """Record output release."""
            self.closed = True

    now = [10.0]
    output = Output()
    with StackLights(
        enabled=True,
        active_low=True,
        clock=lambda: now[0],
        output_factory=lambda chip: output,
        pulse_seconds=2,
    ) as lights:
        lights.finish("FAIL")
        assert output.writes[-1] == ("red", True)
        now[0] = 11
        lights.finish("FAIL")
        lights.update()
        assert lights.buzzer
        now[0] = 12
        lights.update()
        assert output.writes[-1] == ("red", False)
        assert lights.final_result == "FAIL"
        with pytest.raises(ValueError):
            lights.finish("PASS")
        lights.reset()
        assert output.writes[-1] == ("yellow", False)
        lights.finish("REVIEW")
        assert output.writes[-1] == ("red", False)
        lights.reset()
        lights.finish("PASS")
        assert output.writes[-1] == ("green", False)
        lights.reset()
        lights.finish("FAIL")
        lights.silence()
        assert lights.state == "red" and not lights.buzzer
        assert lights.metadata()["bcm_pins"]["buzzer"] == 4
    assert output.closed and output.writes[-1] == ("off", False)
    for value in (0, -1, 31, float("nan")):
        with pytest.raises(ValueError):
            StackLights(pulse_seconds=value)
