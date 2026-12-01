"""Cover configuration mistakes, uncertain transfers and GPIO startup failures.

CS488 Capstone, Team 1.
"""

from pathlib import Path
import sys
import importlib.util
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

VISION = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(VISION), str(VISION / "pi")]
import stack_lights
from common.instance_quality import target_status
from common.pack_crossing import Boundary, RoiCounter, left_defect_boundary
from common.pack_ledger import PackLedger


def test_gpio_discovery_busy_lines_wrong_chip_and_permissions(monkeypatch):
    """Inspect all four lines without claiming GPIO, and report actionable failures."""
    monkeypatch.setitem(sys.modules, "gpiod", None)
    with pytest.raises(RuntimeError, match="requirements-gpio"):
        stack_lights.inspect_chip()
    device = Mock()
    device.__enter__ = Mock(return_value=device)
    device.__exit__ = Mock(return_value=False)
    device.get_info.return_value = SimpleNamespace(label="pinctrl-rp1")
    device.get_line_info.return_value = SimpleNamespace(
        name="GPIO", used=False, consumer=None, direction=SimpleNamespace(name="INPUT")
    )
    api = SimpleNamespace(Chip=Mock(return_value=device))
    monkeypatch.setitem(sys.modules, "gpiod", api)
    metadata = stack_lights.inspect_chip(0)
    assert metadata["lines"]["buzzer"]["bcm"] == 4
    assert device.get_line_info.call_count == 4
    device.get_info.return_value.label = "other"
    with pytest.raises(RuntimeError, match="not the Pi 5"):
        stack_lights.inspect_chip(1)
    monkeypatch.setattr(Path, "glob", lambda *args: [Path("/dev/gpiochip0")])
    with pytest.raises(RuntimeError, match="No accessible"):
        stack_lights.inspect_chip()
    api.Chip.side_effect = PermissionError("permission denied")
    with pytest.raises(RuntimeError, match="permission denied"):
        stack_lights.inspect_chip(0)
    monkeypatch.setattr(
        stack_lights,
        "inspect_chip",
        lambda chip: dict(lines={"buzzer": dict(bcm=4, used=True, consumer="other app")}),
    )
    monkeypatch.setitem(
        sys.modules,
        "gpiod.line",
        SimpleNamespace(
            Direction=SimpleNamespace(OUTPUT="OUTPUT"), Value=SimpleNamespace(INACTIVE=0)
        ),
    )
    with pytest.raises(RuntimeError, match="BCM4"):
        stack_lights.GpiodOutput()
    lights = stack_lights.StackLights(enabled=True)
    with pytest.raises(RuntimeError, match="not open"):
        lights.show("red")
    with pytest.raises(ValueError):
        lights.show("purple")
    with pytest.raises(ValueError):
        lights.finish("incomplete")


@pytest.mark.parametrize(
    "arguments",
    [
        ([2, 0], [0.5, 1], [0, 0.5], 0.025),
        ([0.5, 0], [0.5, 0.01], [0, 0.5], 0.025),
        ([0.5, 0], [0.5, 1], [0, 0.5], 0.2),
        ([0.5, 0], [0.5, 1], [0.5, 0.5], 0.025),
    ],
)
def test_invalid_defect_geometry_is_rejected(arguments):
    """Do not accept off-image points, tiny lines or ambiguous destinations."""
    with pytest.raises(ValueError):
        Boundary(*arguments)


def observation(x, color="orange", identity=1):
    """Create one real observation in a 100 by 100 count area."""
    return dict(track_id=identity, color=color, xyxy_roi=[x - 4, 40, x + 4, 60], confidence=0.95)


def test_new_color_defect_crossing_and_recovered_confirmation():
    """A late confirmed orange can resolves its review; a visible left exit subtracts it."""
    ledger = PackLedger({"orange": 1}, colors=("orange",))
    counter = RoiCounter((100, 100), ledger, reject_boundary=left_defect_boundary(0.3))
    for index in (1, 2):
        counter.update([observation(70)], {}, index, index * 0.03)
    for index in (3, 4, 5):
        counter.update([], {}, index, index * 0.03)
    assert ledger.reviews and ledger.counts["orange"] == 0
    confirmed = {1: dict(color="orange", observations=2)}
    counter.update([observation(70)], confirmed, 6, 0.18)
    assert not ledger.reviews and ledger.counts["orange"] == 1
    for index, x in enumerate((70, 30, 15, 15), 7):
        counter.update([observation(x)], confirmed, index, index * 0.03)
    assert ledger.counts["orange"] == 0
    assert ledger.events[-1]["kind"] == "defect"
    ledger.undo(0.4)
    assert ledger.counts["orange"] == 1


def test_unknown_defect_and_identity_change_require_review():
    """Never subtract a different can or silently relabel an already counted instance."""
    ledger = PackLedger({"orange": 1}, colors=("orange", "blue"))
    counter = RoiCounter((100, 100), ledger, reject_boundary=left_defect_boundary(0.3))
    confirmed = {1: dict(color="orange", observations=2)}
    counter.update([observation(70)], confirmed, 1, 0.03)
    counter.update([observation(70, "blue")], {1: dict(color="blue", observations=2)}, 2, 0.06)
    assert ledger.reviews and ledger.counts["orange"] == 1 and ledger.counts["blue"] == 0
    with pytest.raises(ValueError, match="consecutive"):
        counter.update([], {}, 4, 0.12)
    duplicate = RoiCounter((100, 100), PackLedger(), reject_boundary=left_defect_boundary(0.3))
    with pytest.raises(ValueError, match="more than once"):
        duplicate.update([observation(70), observation(60)], {}, 1, 0.03)
    invalid = RoiCounter((100, 100), PackLedger(), reject_boundary=left_defect_boundary(0.3))
    with pytest.raises(ValueError, match="finite"):
        invalid.update([observation(float("nan"))], {}, 1, 0.03)
    with pytest.raises(ValueError):
        RoiCounter((0, 100), PackLedger(), reject_boundary=left_defect_boundary(0.3))
    with pytest.raises(ValueError):
        RoiCounter((100, 100), PackLedger(), reject_boundary=Boundary([0, 0.5], [1, 0.5], [0.5, 0]))


@pytest.mark.parametrize(
    "colors,expected",
    [
        (["orange"], "TARGET PATTERN CONFIRMED"),
        (["orange", "unknown"], "TARGETS OBSERVED / REVIEW: UNKNOWN EXTRA"),
        (["orange", "blue"], "REVIEW: EXTRA COLORED CANDIDATE"),
        ([], "WAIT: NEED MORE TARGET EVIDENCE"),
    ],
)
def test_presence_status_works_for_registered_colors(colors, expected):
    """Presence diagnostics distinguish unknown extras from a wrong registered hue."""
    assert (
        target_status({i: dict(color=name) for i, name in enumerate(colors)}, {"orange": 1})
        == expected
    )


def test_ledger_rejects_invalid_transactions_without_changing_counts():
    """Reject empty transfers, wrong boxes and reused event IDs before counts change."""
    ledger = PackLedger()
    for event, values, direction, extra in (
        ("", {"red": 1}, 1, {}),
        ("x", {}, 1, {}),
        ("x", {"red": 1}, True, {}),
        ("x", {"red": 1}, 1, {"box": 2}),
    ):
        with pytest.raises(ValueError):
            ledger.apply(event, values, direction, 0, **extra)
    for message in (None, ""):
        with pytest.raises(ValueError):
            ledger.review(message, 0)
    ledger.apply("x", {"red": 1}, 1, 0)
    with pytest.raises(ValueError):
        ledger.apply("x", {"red": 2}, 1, 0)
    assert ledger.counts["red"] == 1
    with pytest.raises(ValueError):
        PackLedger({})


def test_explicit_buzzer_check_uses_fail_pulse_and_releases(monkeypatch):
    """The separate hardware command drives the alarm only when explicitly requested."""
    spec = importlib.util.spec_from_file_location(
        "alarm_checker_test", VISION / "pi/check_lights.py"
    )
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    output = Mock()
    output.buzzer = True
    output.service.side_effect = lambda: setattr(output, "buzzer", False)
    factory = Mock()
    factory.return_value.__enter__ = Mock(return_value=output)
    factory.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(checker, "StackLights", factory)
    monkeypatch.setattr(checker, "inspect_chip", lambda chip: {})
    monkeypatch.setattr(checker.time, "sleep", Mock())
    checker.main(["--buzzer", "--gpio-active-low", "--seconds", "2"])
    output.finish.assert_called_once_with("FAIL")
    output.service.assert_called_once()
    factory.return_value.__exit__.assert_called_once()
    for arguments in (["--seconds", "0"], ["--buzzer", "--seconds", "31"]):
        with pytest.raises(SystemExit):
            checker.main(arguments)
