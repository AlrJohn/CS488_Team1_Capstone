# Color and alarm verification

CS488 · Team 1 · December 1, 2026

We tested the new color and buzzer behavior along with the existing counting code. The complete suite passed **160 test cases and 46 subtests**. Ruff formatting and naming/docstring checks passed, and `verify_models.py` confirmed that the PC checkpoint and Hailo HEF still match their recorded identities. The trained model files were unchanged.

## Coverage and environment

| Measure | Baseline checked before this update | December 1 result |
| --- | --- | --- |
| Passed test cases | 104, plus 46 subtests | 160, plus 46 subtests |
| Executed statements | 2,613 / 3,843 — 68.0% | 4,058 / 4,298 — 94.4% |
| Executed branch outcomes | 640 / 1,194 — 53.6% | 1,056 / 1,320 — 80.0% |
| Coverage.py combined measure | 64.6% | 91.0% |

The source scope remains `vision/common`, `vision/pi`, `vision/windows`, `vision/tools` and `UI_Design/corrected`. Third-party tracker source, tests and private runs retain their existing exclusions. We added no coverage exclusions for this release. Statement coverage counts executed code lines; branch coverage checks the different outcomes of decisions. Both are reported because the combined 91.0% does not mean every error branch has been tested.

The local checks used Windows, Python 3.12.10, NumPy 1.26.4, OpenCV 4.11.0, lap 0.5.12, PySide6 Essentials 6.12.0, pytest 9.2.0, coverage 7.17.3 and Ruff 0.17.5. Qt ran offscreen. The older November 13 result remains in [testing.md](testing.md).

The [function execution inventory](function-coverage-2026-12-01.csv) lists maintained functions and methods with their executed statements and missing branches. All 259 explicit functions/methods had body statements exercised in this run; the missing branches show which alternative paths still need checks. The [test case index](test-case-index-2026-12-01.csv) lists each collected case and its functional requirement mapping. Those numbers refer to the December 1 proposed functional requirements draft; update the mapping if the team renumbers that document.

## What the new checks cover

| Area | Main checks | Proposed FR numbers |
| --- | --- | --- |
| New names and profiles | Reject invalid/reserved names, fit a new hue, require fresh verification of every color, save/reload without changing the shipped profile | 1.3.1, 1.3.5–1.3.8 |
| Yellow | Recognize synthetic yellow strips around a white label; keep the can color separate from the yellow indicator | 1.3, 1.3.7 |
| Counts and defects | Confirm actual observations, count a registered color once, subtract an observed left defect, Undo, zero targets and unexpected colors | 1.0.4–1.0.7, 1.4.10, 1.4.13 |
| Recipes and persistence | Validate quantities, select/save named recipes, retain a new profile after restarting the UI | 1.3.2–1.3.6, 1.4.2 |
| History and export | Preserve old records during migration and retain complete expected/observed maps for added colors | 1.4.6, 1.4.13 |
| Final result and alarm | Freeze before saving; FAIL pulses once and holds red; REVIEW stays silent; Silence leaves the result intact; next box resets; cleanup turns outputs off | 1.0.3, 1.2–1.2.3, 1.4.8–1.4.9 |
| Operator controls | Start, pause/resume, Undo, review, discard confirmation, missing camera, save failure and shutdown | 1.4.1–1.4.5, 1.4.8–1.4.12 |
| Existing framework/build code | ONNX/Hailo input shape/layout/range, failed resource acquisition, model checksums, training splits and overwrite protection | Supporting checks for 1.4.12 |

The sampler, fitter, tracker, counter and ledger run with synthetic images and masks. Camera, Hailo/ONNX, PyTorch, compiler and GPIO boundaries use controlled adapters where their native platform or hardware is needed. The build tests check our commands and manifests; they do not perform real training, graph export or HEF compilation. The worker has both the existing native QThread test and deterministic owner-loop tests, so command paths are included in coverage.

We inspected the recipe, calibration and production layouts at 800 × 600, including a fourth color. The saved [screen images](pi-color-and-alarm-guide.md) show simulated settings/counts with the camera stopped. They are interface documentation. The physical touchscreen, Yellow label and new buzzer workflow still need the Pi checks below.

## Pi test plan

| Case | Requirements | Procedure and expected result | Status |
| --- | --- | --- | --- |
| PI-01 | 1.2, 1.2.2 | Close the counter, run the explicit buzzer check, confirm red plus a short audible pulse, then all outputs off | Planned |
| PI-02 | 1.0.3, 1.2 | Finish an incorrect box in the UI. History shows FAIL, red stays on and the buzzer sounds once for the configured duration | Planned |
| PI-03 | 1.2.3, 1.4.9 | Silence during the pulse; confirm unchanged counts/result and red. Start Next Box with an empty area; confirm reset to yellow and zero counts | Planned |
| PI-04 | 1.3.1, 1.3.5–1.3.8 | Add Yellow using the actual can, collect all colors, verify fresh views and save. Cancel a separate setup and confirm the saved selection stays active | Planned |
| PI-05 | 1.3.2–1.3.4, 1.4.7 | Save/select a recipe containing Yellow. Check every displayed target and the total. Use target zero for an unused registered color | Planned |
| PI-06 | 1.0.4–1.0.7, 1.4.10, 1.4.13 | Pick singles, pairs and groups at normal speed. Check every increment, Yellow defect subtraction and Undo. An unexpected registered color prevents PASS | Planned |
| PI-07 | 1.3.6, 1.4.6, 1.4.13 | Restart the UI, select the saved profile/recipe, inspect history and export CSV. Confirm Yellow quantities and older RGB records remain available | Planned |
| PI-08 | 1.4.3, 1.4.5, 1.4.12 | Pause without moving cans, resume, then test controlled camera failure and Stop. Confirm an error prevents acceptance and resources/outputs close | Planned |
| PI-09 | 1.0.3, 1.2, 1.4.8 | Complete an exact ready recipe and confirm PASS/green/silent. Separately finish matching counts with an unresolved review and confirm REVIEW/red/silent | Planned |

For each Pi trial, save the model identity, active profile, recipe, camera mode, delivered/processed FPS, actual color quantities, observed increments and final result. Keep footage and detailed logs under ignored local output folders. Actual alarm duration, camera throughput and recognition under the mounted lighting will be measured there.

## Repeat the software checks

Use the existing application dependencies plus `vision/requirements-dev.txt` and the UI requirements. From the repository root:

```bash
python -m ruff format --check vision UI_Design/corrected
python -m ruff check vision UI_Design/corrected
python -m pytest -q
python -m coverage run --data-file=vision/runs/module4_20261201/recheck.coverage -m pytest -q
python -m coverage report --data-file=vision/runs/module4_20261201/recheck.coverage --precision=2 --fail-under=90
python vision/tools/verify_models.py
```

Set `QT_QPA_PLATFORM=offscreen` for headless Qt checks. Detailed local coverage JSON and test output are saved under `vision/runs/module4_20261201/`; those generated files stay local. Remaining gaps include some rare tracking ambiguity, device cleanup and application entry-point branches. A physical Pi trial remains separate from these automated checks.
