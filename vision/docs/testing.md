# Test plan

We test recognition, color, identity and pack events separately because a final total of twelve can hide a missed can and a duplicate that cancel each other out. Keep physical quantities or independently reviewed footage as ground truth.

## Software checks

From the repository root, with either current environment installed:

```bash
python vision/tools/verify_models.py
python -m unittest discover -s vision/tests -v
```

These tests cover mask-limited color sampling, touching versus duplicate masks, observed-frame confirmation, ID reconnection, one admission per identity, ordinary disappearance, left defects and over-target totals. The retired color-only prototype's tests remain in Git history; they are not part of the current application suite.

Color tests compare the original check's labels, sampled-pixel counts, votes, coverage, dominance and failure reasons with the full-image calculation while the side fallback is disabled. Cases include hue wrap, image edges, hand-shaped holes, empty/small masks and 0/255 masks. Side-fallback cases cover white centers with narrow red/green/blue strips, one visible side, conflicting sides, small colored patches, background exclusion, glare and rim exclusion, plus the disable control. A Pi pipeline check verifies that recovered side color still needs two observations before counting. Camera tests use a simulated device whose reported FPS differs from delivery. Runner tests verify station settings, cleanup and continued analysis/counting while GUI draws are skipped. These checks do not establish hardware frame rates.

The optional Pi indicator tests use fake outputs to check status mapping, atomic four-line commands, exclusive access and shutdown cleanup. They never drive GPIO. After wiring the LEDs, follow the separate [GPIO cycle and camera checks](../pi/GPIO-WIRING.md).

Ordinary color-limit tests load edited JSON and show that each `interior_sampling` value changes acceptance independently. They also check invalid limits and older profiles without the section. The Pi pipeline has an additional check that a JSON pixel limit affects the actual count decision, with the side fallback disabled to isolate the ordinary check.

Calibration tests cover clicked-mask boundaries, white printing/background rejection, bounded pixel storage, red hue wrap, range separation, unchanged counting thresholds, verification unknowns/wrong colors, guarded saves and unique profile names. A simulated camera/model drives the real screen workflow through collection, fitting, fresh verification and saving. Runner checks verify that the same open camera/backend continue with the saved profile, counting still waits for P, and cancellation creates no recording. Rendered screens are inspected separately. These are software checks without ARM/Hailo hardware or a physical touch display.

## Complete local software suite

Install the platform dependencies, `vision/requirements-dev.txt` and the touchscreen's `UI_Design/corrected/requirements.txt`. From the repository root:

```bash
python -m ruff format --check .
python -m ruff check .
python -m pytest -q
python -m coverage run -m pytest -q
python -m coverage report
```

For headless Qt checks on a Pi or Linux workstation, use `QT_QPA_PLATFORM=offscreen python -m pytest -q`. On Windows PowerShell, set `$env:QT_QPA_PLATFORM='offscreen'` first. These are software checks; they do not open the camera, Hailo device or GPIO.

On November 13, all **104 test cases** passed, along with **46 pytest subtests**. The prior baseline passed 87 cases. The additional checks cover coordinate transforms and invalid ROIs, ONNX/Hailo output-layout agreement, missing/duplicate raw heads, mask clipping and NMS, repeated/undone ledger events, invalid quantities/times, camera orientation/blank frames, source recording and encoding failures. Existing tests continue to check calibration, counting, GPIO cleanup and the integrated touchscreen.

This cleanup was checked with Python 3.12.10, NumPy 2.5.2, OpenCV 5.0.0 and PySide6 Essentials 6.12.0 on Windows. The application dependency files retain their separate workstation/Pi pins. This test environment does not replace a measured Pi/Hailo run.

The coverage run observed **68.0% of executable statements and 53.6% of branches** across the maintained application, including hardware/build paths. Third-party tracker source, tests and private runs are excluded. The [function inventory](function-coverage.csv) identifies all 228 explicit functions/methods in that scope and records executed statements and missing branches. It records execution, not a guarantee that every function has a dedicated unit test. The Qt integration test runs the worker in a native QThread, which this coverage run does not trace; its row therefore understates execution.

Full function coverage remains open. Priorities include the workstation runner/model adapter, Hailo/ONNX resource setup, training/export/compiler entry points and remaining history/navigation/error branches. Test the model adapters against controlled outputs and the HMI actions against expected ledger results, then perform the separate hardware tests below. The selected model hashes also pass `verify_models.py`.

## December 1 update

The [December 1 report](release-tests-2026-12-01.md) records the current suite, broad-scope coverage and requirement mapping. The November 13 results above remain the historical baseline. New cases cover registered colors, fresh verification, profile reuse, unexpected colors, defect/Undo, complete history/export, failed-box alarms and output cleanup. Deterministic worker-loop checks now trace the command paths alongside the existing native QThread test.

## December 8 calibration and recipe checks

The focused suite passed **53 tests and 9 subtests** on Windows. Lint checks passed for the changed Python files:

```bash
python -m pytest vision/tests/test_color_calibration.py vision/tests/test_pi_calibration.py vision/tests/test_registered_colors.py UI_Design/corrected/tests -q
```

New checks cover saving one calibrated color while retaining the other ranges, requiring fresh verification, rejecting overlap with a retained range, and invalidating verification after Recollect. Recipe checks cover preserved quantities, rename persistence, invalid/duplicate names, cancellation and save failures. These results do not establish camera accuracy, Hailo throughput or physical relay behavior.

Pending station checks: calibrate one color with real cans, confirm retained colors still classify correctly, restart after renaming a custom recipe, and run a known pack. Carton-artwork filtering is deferred and is not part of this release or its acceptance evidence. The December 1 report remains a dated record of the earlier all-color workflow.

## December 8 history controls

After the history fixes, `python -m pytest UI_Design/corrected/tests -q` passed **31 tests**. The added tests click buttons through the scaled graphics view and exercise real Qt message dialogs and a non-native Qt file picker. They check confirmed/cancelled clearing, failed deletion, readable details despite malformed JSON, empty history, cancelled exports, source-file overwrite protection, failed export replacement, CSV extension handling, and preservation of additional columns and Unicode text.

These are offscreen Windows Qt checks. Native Pi file-dialog behavior, touchscreen interaction and writing to the intended USB/report location still need a station check.

## Recipe color membership and deletion

The updated UI suite passed **36 tests**. New checks cover adding/removing draft colors, zero targets without deleting calibration, save/restart persistence, deleting an unused color, retaining old profiles and history, protecting saved-recipe dependencies and the last system color, cancellation, profile-write failure, and preserving draft quantities through calibration. The editor was also rendered offscreen to inspect its control spacing and contrast. Live Pi touchscreen operation remains a separate check.

## Recipe editing and cascading color deletion

The revised UI suite passes **41 tests**. New checks cover editing/cancelling/saving recipes, names-only selection and displayed details, visible management buttons, Station Recipe migration, deleting the last recipe and recreating one, confirmation text listing affected recipes, color removal across multiple recipes, disabled production for empty recipes, restart persistence, and failed writes preserving active settings. A rendered eight-color recipe confirms the quantities wrap beneath the names-only list. Physical Pi interaction still needs a station check.

## Controlled camera sequence

1. Check complete label visibility across the intended movement, ROI, defect line and orientation. Start with an empty count area and carton.
2. Pick singles, pairs and four-can groups. Vary the color order. For every group, compare the count increment with the actual number, not just the final total.
3. Complete repeated 4/4/4 packs at normal speed. Include brief hand coverage, touching cans, label rotation, glare and different operators.
   For white-label cases, face the label toward the camera and test both colored sides visible, then one side obscured. Check `color_analysis.sampling_method` and side votes in the log. Include green artwork on blue cans and cans tilted sideways; the side fallback has not been validated for those physical cases.
4. After admitting a known can, move it visibly from right to left across the defect line. Confirm one subtraction of the correct color. An uncounted can first appearing on the defect side must not subtract someone else's can.
5. Test an ordinary return through another edge: under the current assumption it stays counted. Test lost crossing evidence and verify that the program requests review rather than inventing a removal.
6. Clear the area before a new box. Windows N saves/prepares and requires P again; Pi N immediately resets the active counter. Confirm no previous-box identities or counts carry over.

Do not hide errors by capping quantities at four, forcing a color or assuming every grab contains four cans. A REVIEW result requires an independent count check. Acknowledging it does not repair the ledger.

## Recording and metrics

Keep raw/annotated footage and per-frame logs under ignored `vision/runs/`. On the Pi, use `--save-source --save-preview` for an error investigation. For operating-throughput measurements, omit image-saving flags and measure that mode separately.

Record the model hash, settings, camera view and requested versus delivered frame rate. Report exact group count, color errors/unknowns, missed/duplicate admissions, defects, review frequency, processed FPS and latency distribution. In particular, distinguish Hailo inference from the complete processing and recording loop. Host timing is not a measurement of sensor-to-display delay.

## Training and evaluation separation

Keep entire pickup cycles or recordings in one split. Adjacent frames from the same motion must not be divided randomly between training and test. Reserve untouched recordings before selecting training frames. Hailo calibration uses training images only. Reviewed failure recordings can become regression material, but no longer count as fresh independent evaluation once they guide a change.

The raw dataset and split manifests remain private. Public documentation records the method and aggregate findings. Publishing a new performance figure should identify the hardware, recording mode, grab size and whether that footage was already used for development.
