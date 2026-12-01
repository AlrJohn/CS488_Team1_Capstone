"""Optional status outputs for breadboard LEDs or an external relay interface.

BCM17 / physical 11 = red; BCM27 / physical 13 = yellow;
BCM22 / physical 15 = green. Bare LEDs use active-high outputs and resistors;
verified low-trigger relay inputs use active-low outputs and a safe 3.3 V interface.
Importing this module never opens GPIO. Hardware is opened only with --gpio.


CS488 Capstone, Team 1.
"""

from pathlib import Path
import warnings
import time
import math

PINS = {"red": 17, "yellow": 27, "green": 22}
BUZZER_PIN = 4
OUTPUT_PINS = dict(PINS, buzzer=BUZZER_PIN)


def status_color(pack=None):
    """Translate the existing ledger decision; never infer readiness from total alone."""
    if pack is None:
        return "yellow"
    counts, recipe = pack.get("counts", {}), pack.get("recipe", {})
    if (
        pack.get("reviews")
        or pack.get("status") in ("REVIEW", "OVER TARGET")
        or any(counts.get(c, 0) > n for c, n in recipe.items())
    ):
        return "red"
    if (
        pack.get("status") == "RECIPE REACHED"
        and pack.get("ready") is True
        and recipe
        and counts == recipe
    ):
        return "green"
    return "yellow"


def inspect_chip(chip=None):
    """Read controller/line metadata only. This does not claim or change any pin."""
    try:
        import gpiod
    except ImportError as exc:
        raise RuntimeError(
            "Install vision/pi/requirements-gpio.txt with the same Python used to run the counter"
        ) from exc
    paths = (
        [Path(f"/dev/gpiochip{chip}")]
        if chip is not None
        else sorted(Path("/dev").glob("gpiochip*"))
    )
    errors = []
    for path in paths:
        try:
            with gpiod.Chip(str(path)) as device:
                info = device.get_info()
                if info.label != "pinctrl-rp1":
                    if chip is not None:
                        raise RuntimeError(
                            f"{path} is {info.label}, not the Pi 5 header controller pinctrl-rp1"
                        )
                    continue
                lines = {}
                for color, pin in OUTPUT_PINS.items():
                    line = device.get_line_info(pin)
                    lines[color] = dict(
                        bcm=pin,
                        name=line.name,
                        used=line.used,
                        consumer=line.consumer,
                        direction=line.direction.name,
                    )
                return dict(path=str(path), label=info.label, lines=lines)
        except OSError as exc:
            errors.append(f"{path}: {exc}")
    raise RuntimeError(
        "No accessible Pi 5 RP1 GPIO controller found. Check /dev/gpiochip* permissions. "
        + "; ".join(errors)
    )


class GpiodOutput:
    """Request all outputs initially off, with polarity handled by libgpiod."""

    def __init__(self, chip=None, *, active_low=False):
        """Claim the four RP1 lines exclusively with all outputs initially off."""
        self.info = inspect_chip(chip)
        import gpiod
        from gpiod.line import Direction, Value

        busy = [
            f"BCM{v['bcm']} ({v['consumer']})" for v in self.info["lines"].values() if v["used"]
        ]
        if busy:
            raise RuntimeError("GPIO already in use: " + ", ".join(busy))
        self._value = Value
        self._request = gpiod.request_lines(
            self.info["path"],
            consumer="yards-stack-lights",
            config={
                tuple(OUTPUT_PINS.values()): gpiod.LineSettings(
                    direction=Direction.OUTPUT, active_low=active_low, output_value=Value.INACTIVE
                )
            },
        )

    def write(self, color, buzzer=False):
        """Set all four lines together so only the requested color is active."""
        self._request.set_values(
            {
                pin: self._value.ACTIVE
                if (buzzer if name == "buzzer" else name == color)
                else self._value.INACTIVE
                for name, pin in OUTPUT_PINS.items()
            }
        )

    def close(self):
        """Release this driver's GPIO request."""
        self._request.release()


class StackLights:
    """One active color, no repeated writes, and all off before releasing GPIO."""

    def __init__(
        self,
        *,
        enabled=False,
        chip=None,
        active_low=False,
        output_factory=None,
        pulse_seconds=2.0,
        clock=time.monotonic,
    ):
        """Configure optional outputs without opening or changing GPIO."""
        if (
            type(pulse_seconds) not in (int, float)
            or not math.isfinite(pulse_seconds)
            or not 0 < pulse_seconds <= 30
        ):
            raise ValueError("Buzzer pulse must be more than zero and at most 30 seconds.")
        self.pulse_seconds = pulse_seconds
        self._clock = clock
        self.final_result = None
        self.buzzer = False
        self._deadline = None
        self.enabled = enabled
        self.chip = chip
        self.active_low = active_low
        self.state = "off"
        self._output = None
        # Test/alternate outputs accept logical color names; only the GPIO
        # adapter translates those names into the selected electrical polarity.
        self._factory = output_factory or (
            lambda chip: GpiodOutput(chip, active_low=self.active_low)
        )

    def __enter__(self):
        """Open the output driver only when GPIO is enabled."""
        if self.enabled:
            self._output = self._factory(self.chip)
        return self

    def show(self, color, buzzer=False):
        """Validate the requested light and write only when its state changes."""
        if color not in (*PINS, "off"):
            raise ValueError(f"Invalid stack light: {color}")
        if not self.enabled:
            return
        if color == self.state and buzzer == self.buzzer:
            return
        if self._output is None:
            raise RuntimeError("GPIO controller is not open")
        self._output.write(color, buzzer=buzzer)
        self.state, self.buzzer = color, buzzer

    def update(self, pack=None):
        """Display the light selected by the shared carton-status rules."""
        self.service()
        if self.final_result is None:
            self.show(status_color(pack))

    def finish(self, status):
        """Latch a saved result; FAIL starts one timed pulse on the fourth relay.

        Repeating the same final result does not restart its alarm. Call reset
        only when the operator starts the next box. Camera work continues while
        service checks the monotonic deadline on the owning worker thread.
        """
        if status not in ("PASS", "FAIL", "REVIEW"):
            raise ValueError("Final result must be PASS, FAIL or REVIEW.")
        if self.final_result is not None:
            if status != self.final_result:
                raise ValueError("Start the next box before changing a saved result.")
            return
        self.final_result = status
        self._deadline = self._clock() + self.pulse_seconds if status == "FAIL" else None
        self.show("green" if status == "PASS" else "red", buzzer=status == "FAIL")

    def service(self):
        """End an expired alarm pulse while retaining the final red light."""
        if self._deadline is not None and self._clock() >= self._deadline:
            self.silence()

    def silence(self):
        """Stop the buzzer without changing a saved result, counts or light."""
        self._deadline = None
        self.show(self.state, buzzer=False)

    def reset(self):
        """Clear the previous result and alarm when a new box starts."""
        self.final_result = None
        self._deadline = None
        self.show("yellow", buzzer=False)

    def metadata(self):
        """Return pin assignments, polarity and controller information for the log."""
        return dict(
            enabled=self.enabled,
            bcm_pins=dict(OUTPUT_PINS),
            pulse_seconds=self.pulse_seconds,
            final_result=self.final_result,
            buzzer_active=self.buzzer,
            active_high=not self.active_low,
            active_low=self.active_low,
            controller=getattr(self._output, "info", None),
        )

    def close(self):
        """Turn all lights off and release outputs, including after a write failure."""
        output, self._output = self._output, None
        if output is not None:
            try:
                output.write("off", buzzer=False)
            finally:
                output.close()
                self.state, self.buzzer = "off", False
                self._deadline = None

    def __exit__(self, exc_type, exc, traceback):
        """Close outputs while preserving any original processing exception."""
        try:
            self.close()
        except Exception as cleanup_error:
            if exc is None:
                raise
            warnings.warn(f"GPIO cleanup failed: {cleanup_error}", RuntimeWarning)
        return False
