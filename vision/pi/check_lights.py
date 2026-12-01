"""Inspect GPIO, cycle the lamps or explicitly test the fourth relay's buzzer.

CS488 Capstone, Team 1.
"""

import argparse
import json
import time
from stack_lights import StackLights, inspect_chip


def main(argv=None):
    """Inspect GPIO metadata or run the explicitly selected physical light cycle."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpio-chip", type=int, help="Override RP1 /dev/gpiochip number")
    parser.add_argument(
        "--gpio-active-low",
        action="store_true",
        help="LOW activates a verified 3.3 V compatible relay input",
    )
    parser.add_argument(
        "--cycle", action="store_true", help="Actually drive red, yellow, green; wire first"
    )
    parser.add_argument("--seconds", type=float, default=2.0, help="Seconds per LED during --cycle")
    parser.add_argument(
        "--buzzer",
        action="store_true",
        help="Test a final FAIL pulse on BCM4; wire the fourth relay first",
    )
    args = parser.parse_args(argv)
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    if args.buzzer and not args.seconds <= 30:
        parser.error("Buzzer test duration must be at most 30 seconds")
    print(json.dumps(inspect_chip(args.gpio_chip), indent=2), flush=True)
    if args.cycle or args.buzzer:
        with StackLights(
            enabled=True,
            chip=args.gpio_chip,
            active_low=args.gpio_active_low,
            pulse_seconds=args.seconds if args.buzzer else 2.0,
        ) as lights:
            for color in ("red", "yellow", "green") if args.cycle else ():
                print(color, flush=True)
                lights.show(color)
                time.sleep(args.seconds)
            if args.buzzer:
                print("Final FAIL: red plus timed buzzer pulse", flush=True)
                lights.finish("FAIL")
                while lights.buzzer:
                    time.sleep(0.02)
                    lights.service()
        print("All off; GPIO released.", flush=True)
    else:
        print("Read-only check: no GPIO outputs were changed.", flush=True)


if __name__ == "__main__":
    main()
