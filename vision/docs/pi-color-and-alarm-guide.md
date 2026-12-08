# Pi color setup and failed-box alarm

CS488 · Team 1 · Updated December 8, 2026

We added named colors so the station can work with labels beyond red, green and blue. Yellow is the next color we will test. The model still finds each can, and OpenCV checks the pixels inside its mask. Adding a color changes the saved color profile and recipes; it does not change the trained model or require a new HEF.

The December 8 update allows calibration of one color while retaining the others, and adds **Rename** for custom recipes on the recipe-selection page. Recipes, including Station Recipe, can now be edited, renamed and deleted. The recipe list shows only names; selection shows the quantities below. Box-artwork filtering remains on hold and is not included in the shared application.

## Update and start the Pi

Close the counter, calibration window and GPIO checker before updating. Use the same Python environment that already runs Hailo on this Pi. If `git status --short` shows local code or configuration edits, preserve them using [UPDATING.md](../pi/UPDATING.md) before pulling.

From the repository root:

```bash
git pull --ff-only
python UI_Design/corrected/main.py --backend hailo --source 0 --gpio --gpio-active-low --camera-fps 60
```

There are no new dependency packages or model files for this update. A fresh installation still needs the existing [Pi dependencies](../pi/README.md) and [Qt dependencies](../../UI_Design/corrected/requirements.txt). Use the Pi desktop so the touchscreen window can open.

Keep any working `--runtime-config`, `--view-config`, camera or GPIO-chip options from your current launch command. A `--color-config` path explicitly selects that file and takes priority over the profile remembered by the UI. After saving a newer profile in the UI, remove an old `--color-config` argument on later launches, or replace it with the new saved path.

## Add Yellow and test it

1. Open **Configure Batch**, then **Create New** to reach the recipe editor. Select **Add New Color** and enter **Yellow**. Use **Calibrate Colors** when adjusting colors that are already registered.
2. Wait for the camera check and model to load. The screen shows camera-only delivery FPS separately from setup processing FPS. Inspect the feed for blur, glare and complete can visibility before collecting colors.
3. Show one can inside the yellow area. Select its known color in the list, then click a colored part of its label. Avoid the white label, silver top and hand. The highlighted mask must belong to that can.
4. Press **Collect** and turn the can slowly. The default collection needs 30 accepted observations. Collect Yellow; optionally repeat for any existing colors you want to recalibrate. You can calibrate just one color. Uncollected colors retain their saved ranges, and the fitter checks that new ranges do not overlap them.
5. Press **Fit**. Show each collected color again using fresh movements, then press **Verify**. Every collected color must pass. The default verification uses 24 observations, needs at least 22 correct and allows no wrong known-color observations. Missing masks and unknown colors count as failed observations.
6. Select **Save & Use** after all collected colors pass. The new profile is saved under `vision/configs/local/color-profiles/`. The UI remembers its path in `UI_Design/corrected/local/station_state.json`. Cancel leaves the previous profile selected.
7. Set recipe quantities and save a named recipe. Use **Add existing color...** for other calibrated colors and **Remove** to exclude a row without deleting its calibration. **Delete Color** lists the affected recipes and asks for confirmation, then removes the color from those recipes and the system. Recipes left empty remain editable but cannot start production. A zero quantity excludes that color from the recipe while keeping its calibration. For an initial Yellow trial, one of each RGB/Y color gives a four-can test. Move to a complete 12-can recipe once there are enough cans for independent count checks.
8. Open **Production Run**, clear the counting area and press **Start Box**. Pick the cans at normal speed. Check each increment, then select **Finish Box**. Include a left-side defect removal and Undo in a separate trial.

Yellow label pixels and the yellow stack light have separate roles. A correctly completed recipe containing yellow cans still produces a green result. A confirmed registered color with a zero target is counted as unexpected and prevents PASS.

If Fit reports that two colors are too similar, recollect clear patches under steady lighting. White, gray, black and metallic surfaces do not provide a stable hue for this method. A new label also needs a physical mask-detection check: color setup cannot recover a can the model cannot see.

The screens below show the interface with simulated Yellow settings and counts, with the camera stopped. They document the controls and layout.

![Recipe editor with an additional registered color](images/ui/2026-12-01_configure_layout.png)

![Live setup controls](images/ui/2026-12-01_color_setup_layout.png)

![Production count table](images/ui/2026-12-01_run_layout.png)

## Finish Box and the buzzer

| State | Indicator and sound |
| --- | --- |
| Setup, incomplete active box or pause | Yellow, silent |
| Active over-target count or review | Red, silent |
| Exact ready recipe | Green, silent |
| Saved PASS | Green, silent until the next box |
| Saved FAIL | Red plus a two-second buzzer pulse; red stays on until the next box |
| Saved REVIEW | Red, silent until the next box |
| Orderly Stop or exit | All outputs off and GPIO released |

Finish Box freezes counting before saving the authoritative snapshot. An incomplete box becomes FAIL when it is finished. Matching quantities with pending confirmation, framing warnings or unresolved review become REVIEW. If history cannot be saved, the UI reports the error and keeps the box paused for a retry.

**Silence** stops an active pulse without changing quantities, history or the red light. **Start Next Box** clears the final indication, counts, tracking and review state. Clear the counting area before starting again. GPIO access is owned by the worker; the alarm deadline is checked during its loop without sleeping for the pulse duration. A stalled device call can delay that check, so measure the actual pulse during the Pi trial.

The pulse length comes from `runtime.json`:

```json
"indicators": {
  "buzzer_pulse_seconds": 2.0
}
```

`--buzzer-seconds 1.5` overrides it for a run. Allowed values are greater than zero and at most 30 seconds. Existing station files without this section use two seconds.

## Wiring and a separate alarm check

The confirmed wiring uses active-low relay inputs. Keep 24 V on the relay contact side, separate from Pi control pins. The complete diagram and power connections are in [STACK-LIGHT-WIRING.md](../pi/STACK-LIGHT-WIRING.md).

| Function | BCM GPIO | Physical pin | Relay input | Switched lamp lead |
| --- | --- | --- | --- | --- |
| Red | 17 | 11 | IN1 / K1 | Red |
| Yellow | 27 | 13 | IN2 / K2 | Yellow/orange |
| Green | 22 | 15 | IN3 / K3 | Green |
| Buzzer | 4 | 7 | IN4 / K4 | Purple |

With the counter closed, this command tests the two-second red/buzzer output, then turns everything off:

```bash
python vision/pi/check_lights.py --gpio-active-low --buzzer --seconds 2
```

For terminal counting, the existing command still works:

```bash
python vision/pi/run.py --backend hailo --source 0 --gpio --gpio-active-low --camera-fps 60
```

Press **P** to start, **F** to finish and hold the result, **B** to silence, **N** to reset/start the next box, or **Q** to exit. To register Yellow through the terminal setup screen, add `--calibrate --register-color Yellow`. Select the saved profile later with `--color-config /path/to/colors-....json`. Terminal recipes come from `runtime.json`; use canonical names such as `yellow`, and leave unused registered targets at zero.

## Files to change

| File or class | Responsibility |
| --- | --- |
| `common/color_registry.py` | Stable names, quantity validation and overlay colors. Spaces in names become underscores in saved IDs. |
| `common/settings.py`, `color_analysis.py` | Validate the profile and classify actual mask pixels using all registered ranges. The interior and side evidence limits remain in the color JSON. |
| `common/color_calibration.py` | Fit separate ranges, verify fresh observations and save a new profile. |
| `pi/yardspi/calibration.py`, `corrected/color_setup.py` | Terminal and touchscreen setup, using the same calibration session. |
| `common/instance_memory.py`, `observer.py` | Preserve physical identities and actual two-of-five color evidence. |
| `common/pack_crossing.py`, `pack_ledger.py` | Admit each can once, subtract observed left defects, retain reviews and support Undo. |
| `pi/yardspi/pipeline.py` | Connect masks, color, tracking and ledger for each frame. |
| `pi/stack_lights.py` | Claim four GPIO lines, select lights, hold final results and service the buzzer deadline. |
| `corrected/vision_runtime.py`, `worker.py` | Own model/camera/GPIO, serialize controls and publish snapshots to Qt. |
| `corrected/main.py` | Recipe controls, production counts and operator navigation. |
| `corrected/profile_store.py`, `recipe_store.py` | Remember the selected profile and validate named recipes. |
| `corrected/history_store.py`, `widget.py` | Save complete expected/observed quantities, preserve older records and export all colors. |

The code is shared between the terminal and touchscreen. Keep detection changes in the common/Pi modules so the two entry points continue to use the same rules. [Architecture](architecture.md), [coding conventions](coding-conventions.md) and the [test report](release-tests-2026-12-01.md) cover the implementation and checks.
