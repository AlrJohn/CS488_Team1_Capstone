# Pi touchscreen with the Yards vision counter

This application connects the corrected Qt design to the counter already used on the Raspberry Pi. The model, OpenCV color processing, tracking, defect handling and stack-light decisions come from `vision/pi/` and `vision/common/`. The UI calls those modules directly instead of starting `run.py` as a second process.

## Install and start

Use a terminal on the **Pi desktop**, open the repository root, and activate the same Python environment that runs `vision/pi/run.py` successfully. Keep its existing HailoRT, OpenCV, NumPy, tracker and GPIO packages.

Install the additional Qt dependency once, then launch:

```bash
python -m pip install -r UI_Design/corrected/requirements.txt
python UI_Design/corrected/main.py --backend hailo --source 0 --gpio --gpio-active-low
```

`--gpio` enables the stack light; `--gpio-active-low` uses the existing low-trigger relay wiring. For a camera-only test, leave both flags out. Pin assignments stay in `vision/pi/stack_lights.py`: BCM17 red, BCM27 yellow and BCM22 green. BCM4 / physical pin 7 controls the buzzer through relay IN4. Final FAIL pulses the buzzer and holds red until the next box.

Close `run.py` and any GPIO test before Production Run. Only one program should own the camera, Hailo and relay pins. This UI needs a desktop display; an ordinary SSH terminal alone will not show it. `--windowed` opens a resizable window. Escape closes the application and releases its hardware.

## Add or calibrate colors

Open Configure Batch, then Create New. **Add New Color** registers a new name such as Yellow and opens live setup. **Calibrate Colors** adjusts the current set. Collect one or more colors, Fit, verify fresh movements of the collected colors, then Save & Use. Colors you do not collect retain their saved ranges. New colors must be collected and verified before saving. Profiles and recipes remain local; quantities of zero exclude a color while keeping it detectable. See the [complete color/alarm guide](../../vision/docs/pi-color-and-alarm-guide.md) for the procedure, saved-profile precedence and test sequence.

## Choose colors for a new recipe

**Create New** starts an empty recipe. Next to **Add New Color**, use **Add existing color...** to select a color already calibrated on the station. It appears as a row with an initial quantity of one; adjust **Cans per box** as needed. Colors already in the draft are omitted from the dropdown.

Each row's **Remove** button removes that color only from the current recipe. Its calibration stays registered, it can be added again, and other saved recipes are unchanged. Removed colors have a zero target when the recipe is saved, so detecting one during that recipe still counts as an unexpected color. Save Configuration requires at least one positive quantity. Adding or recalibrating a color preserves the other unsaved draft quantities.

**Delete Color**, to the right of **Calibrate Colors**, opens a selector for system colors and asks for confirmation. This removes the selected unused color from the active station profile and from the current draft. Colors required by a saved recipe (including Station Recipe) cannot be deleted; the dialog lists those recipes. At least one system color must remain. The original profile is retained as a backup, and history is unchanged. The selected replacement profile is remembered across launches; an explicit `--color-config` launch option still overrides that remembered selection.

## Rename a custom recipe

1. Open **Configure Batch** and select a saved custom recipe.
2. Press **Rename**, edit the prefilled name, and confirm. Names must be nonempty and unique; Cancel leaves the recipe unchanged.
3. The table selects the renamed recipe. Quantities stay unchanged, and the new name is saved in `local/recipes.json` for the next launch.

The built-in **Station Recipe** cannot be renamed. Past inspection history keeps the recipe name recorded when each box was finished.

## Run a box

1. Choose **Configure Batch** to select or create a recipe. The initial **Station Recipe** comes from the active `runtime.json`; its normal target is four of each color.
2. Open **Production Run** and wait for the model/camera to load. The preview shows the yellow counting area and pink left defect line. Counting has not started.
3. Clear the counting area and press **Start Box**. Confirmed cans count once; the existing left-side defect rule subtracts removed cans.
4. Yellow means setup, incomplete counts or waiting for confirmation. Green follows the shared counter's ready decision. Red means over target or review. A matching total alone is not enough for green.
5. **Pause** retains counts and stops analysis while preview continues. Keep cans still during a pause; movement during that time is not inspected. **Undo** reverses the last ledger count action. **Review** clears review flags after checking the actual carton; it does not edit quantities.
6. Press **Finish Box**. The worker freezes counting and sends its final snapshot before history is saved. An exact, ready recipe saves as PASS; mismatched counts save as FAIL; matching counts with pending checks, framing warnings or review save as REVIEW.
   Saved FAIL holds red and sounds a short pulse; saved REVIEW holds red silently. **Silence** stops an active pulse without changing the result. The default duration is two seconds, configurable under `runtime.json` → `indicators.buzzer_pulse_seconds` or with `--buzzer-seconds`.
7. Position the next carton, clear the area, then press **Start Next Box**. This resets counts and tracking together. Counting never restarts automatically while a result dialog is open.

The existing assumption still applies: a confirmed can in the counting area is treated as packed. The camera does not verify release inside the carton. Stop/Back to Home closes the hardware; an unsaved box with counts prompts before leaving.

## Inspection history controls

Open **Inspection History** from Home. Select a row and press **View Details** (or double-click the row) to see its recipe, status, and expected/observed quantities. Older RGB records remain readable; damaged color-detail fields are reported without closing the page.

**Export Report** opens a save dialog for a separate CSV. Choose a writable location, such as a mounted USB drive. A missing `.csv` extension is added automatically. The export includes all loaded records and color quantities; the completion message shows the saved path. Cancel leaves files unchanged. Export cannot overwrite the source history file, and a failed write leaves an existing report intact.

**Clear History** asks for confirmation, defaulting to No. Yes deletes the saved inspection history and resets the displayed table and totals. Export first if you need a copy. Recipes, calibration profiles and production-session logs are unaffected. If deletion fails, the records remain visible and an error is shown. **Refresh History** reloads the saved records.

History dialogs open on the main application window so they remain accessible from the scaled touchscreen page. Check these controls on the live Pi display after updating, including export to the intended report destination.

## Reuse the station settings

There is no second copy of station settings inside the UI:

| Active file | Settings |
| --- | --- |
| `vision/configs/runtime.json` | Inference, tracking, confirmation, station recipe and `rotate_180`. |
| `vision/configs/colors.json` | HSV ranges and interior/side color sampling. |
| `vision/configs/view.json` | Counting ROI and left defect boundary. |

Rotation is applied before analysis and display. The same configuration overrides are accepted:

```bash
python UI_Design/corrected/main.py --backend hailo --source 0 --gpio --gpio-active-low \
  --config-dir vision/configs/local/station \
  --color-config vision/configs/local/color-profiles/YOUR-SAVED-PROFILE.json
```

Replace the example paths with existing files. Individual `--runtime-config`, `--color-config` and `--view-config` options override `--config-dir`. A calibration profile can contain extra calibration information; the pipeline reads its color settings as it does in `run.py`.

**Configure Batch** provides recipe selection and the editor. Use **Calibrate Colors** in the editor for touchscreen setup; **Save & Use** remembers the profile for later launches. Terminal setup with `run.py --calibrate` remains available as an alternative. To use a terminal-generated profile, close that counter and launch the UI with `--color-config` pointing to the saved file. See the [profile precedence rules](../../vision/docs/pi-color-and-alarm-guide.md).

Camera defaults are 1280×720, MJPG, requested 30 FPS, preview 10 FPS, as in the terminal runner. To repeat a working 60 FPS request, add `--camera-fps 60`. Other overrides are `--camera-width`, `--camera-height`, `--camera-format` and `--preview-fps`. Requests do not guarantee delivery or model throughput. On-screen **analyzed FPS** measures the processing loop separately from the requested camera rate.

`station_settings.json` stores camera/preview defaults. Selecting a UI recipe overrides the session's target without rewriting `runtime.json`. Custom recipes stay in ignored `local/recipes.json`.

## How the files connect

```text
Qt Designer pages -> main.py -> worker.py
                                  |
                           vision_runtime.py
                                  |
          vision/pi/yardspi/{camera,backends,pipeline}.py
                                  |
                    vision/common/ processing
                                  |
               shared pack ledger -> stack_lights.py
                                  |
                   snapshots back to Qt widgets
```

| File | Responsibility |
| --- | --- |
| `main.py` | Navigation, buttons, count labels and saving a finished box. Widget changes stay on Qt's main thread. |
| `branding.py` | Shared Yards logo loader. Preserves image proportions and loads the image independently of the launch folder. |
| `worker.py` | Camera/analysis loop and queued Start, Pause, Undo, Review and Finish commands. Owns the camera/model on a separate thread. |
| `vision_runtime.py` | Adapter to the existing Pi modules: config/model validation, rotation, overlay, GPIO calls and session logs. |
| The four `.ui` files | Designer layouts and styling. Some preview/control positions are arranged in `main.py`. |
| `recipe_store.py` | Validate and save named custom recipes. |
| `history_store.py` | Save one completed carton to CSV. |
| `widget.py` | History table, details and CSV export. Matched counts/differences compare quantities, rather than measuring physically defective cans. |
| `station_settings.json` | Camera source, dimensions, format, requested FPS and preview limit. |
| `color_setup.py` | Touchscreen collection and fresh verification using the production model and shared sampler. |
| `profile_store.py` | Remember the selected verified profile between launches. |
| `Yards*Can.webp` | Retained Designer image assets; recipe quantities use a dynamic color table. |
| `yards_logo.png` | Shared logo on Home, Configure Batch, Recipe Selection, Production Run and Inspection History. Header positions are arranged in `main.py` and the history layout in `widget.py`. |
| `tests/test_integration.py` | Hardware-free tests of the adapter, worker and controls. |

For detection changes, edit the shared Pi/common modules or JSON settings instead of adding another detector here. `Pipeline` has one optional session recipe argument; existing `run.py` calls retain their behavior.

The worker analyzes every image it reads while limiting preview updates to 10 FPS. At most one unconsumed preview is queued, so a slow screen cannot build a backlog. Mask drawing stays inside each can rectangle and only runs when a preview is due. Actual throughput still needs to be measured on the Pi.

## Local output and updates

History goes to `UI_Design/corrected/local/inspection_history.csv`. Production sessions save settings, per-frame observations/timing, pack events and a summary under `vision/runs/pi-ui/<session>/`. Images and videos are not recorded by this UI. These output folders are ignored by Git.

Before pulling onto a Pi with local edits, follow [the Pi update instructions](../../vision/pi/UPDATING.md). Preserve campus HSV and rotation changes. Keep the existing `.hef` and its matching identity JSON in `vision/models/`; the UI checks the same model identity as the terminal runner.

History retains legacy RGB columns and adds `Expected JSON` and `Observed JSON` containing every color. Older CSV files receive a backup before an atomic schema migration. New history and exports preserve additional quantities.

## Verification

Local tests use synthetic masks/camera frames. They exercise the real pipeline and ledger, recipe overrides, rotation, logging, GPIO cleanup through a fake output, bounded preview delivery, final-count saving and Qt page loading. They do not verify physical lights or Hailo inference.

With Qt, OpenCV, NumPy, lap and pytest in a test environment:

```bash
python -m pytest UI_Design/corrected/tests vision/tests/test_pi_pipeline.py vision/tests/test_pi_runner.py vision/tests/test_stack_lights.py -q
```

For the December 8 changes, also calibrate one color, confirm the other saved ranges are retained, and rename a custom recipe before restarting the app to confirm persistence. The experimental carton-artwork filter is on hold and is not part of this application.

On the Pi, confirm preview orientation/ROI, then run a known 12-pack and one defect removal. Compare displayed counts, history and actual light states. Test Pause/Resume and Start Next Box with the area clear. Keep the session folder if behavior differs from the terminal program.
