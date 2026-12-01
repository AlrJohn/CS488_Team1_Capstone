# How the current counter works

Our Python application combines a can-instance model with OpenCV color analysis and a persistent carton ledger. The model predicts `can`, not a beer name or a red/green/blue class. Those colors are determined from pixels inside each predicted can mask.

```mermaid
flowchart TD
    A[USB image and orientation] --> B[Count ROI plus tracking context]
    B --> C[PC PyTorch or Pi Hailo inference]
    C --> D[Individual boxes and masks]
    D --> E[HSV label pixels and unknown results]
    E --> F[Duplicate filtering and physical-instance memory]
    F --> G[Two-of-five observed color confirmation]
    G --> H[ROI admission or observed left defect]
    H --> I[Per-box ledger, preview and saved evidence]
```

## Entry points and responsibilities

| Component | Actual code |
| --- | --- |
| Windows camera, O/D geometry controls, trial lifecycle and rendering | `windows/run.py` |
| Windows model prediction and contour display | `windows/detector.py` |
| Pi capture, Hailo backend selection, rendering and timing | `pi/run.py` |
| Camera configuration and delivery measurement without a model | `pi/yardspi/camera.py` |
| HailoRT streams / optional ONNX verification backend | `pi/yardspi/backends.py` |
| Raw-head reconstruction, box NMS and instance masks | `pi/yardspi/decoding.py` |
| Pi stage orchestration | `pi/yardspi/pipeline.py` |
| Pi live color setup, separate from the carton ledger | `pi/yardspi/calibration.py`; fitting in `common/color_calibration.py` |
| Optional Pi breadboard LEDs, existing pack status to GPIO output | `pi/stack_lights.py`; wiring/test in `pi/GPIO-WIRING.md` and `pi/check_lights.py` |
| Touchscreen navigation, recipe controls and final history saving | `../../UI_Design/corrected/main.py`, `widget.py`, `recipe_store.py`, `history_store.py` |
| Touchscreen camera thread and adapter to this same pipeline | `../../UI_Design/corrected/worker.py`, `vision_runtime.py` |
| HSV votes, duplicate masks, tracking, confirmation, ledger and defect rules | `common/`, documented in its [file map](../common/README.md) |

The Pi's central call is `row, masks = pipeline.process(frame, now)`. The frame is an oriented BGR image. The returned row includes observations, confirmed identities/colors, counts, reviews, events and timing. Returned display masks are cropped to the count ROI. Color classification happens earlier on the context masks.

With `--calibrate`, the Pi opens the same camera/backend for a separate setup screen before creating a recording or advancing any counts. The screen measures camera-only delivery, collects labeled mask pixels for each color, fits distinct HSV ranges, then evaluates fresh observations through the shared color sampler. Unknowns and missing masks count against verification. A saved profile contains the effective ordinary/side settings and setup metrics, but no images or pixel arrays. Save & Test loads the new profile into a fresh Pipeline and returns to the counter's setup state; P is still required to start counting. Cancel releases resources without starting a run. See the [calibration walkthrough](../pi/CALIBRATION.md).

## Images, model input and masks

The camera source is 1280×720. The count ROI excludes waiting stock; a surrounding crop with approximately 20% padding supports tracking near its edges. A can's box center establishes ROI membership. A mask touching the yellow edge is not necessarily clipped at the physical camera edge, because the larger context can still see it.

The Pi letterboxes the crop to 320 high × 640 wide and converts BGR to RGB. The HEF accepts NHWC RGB values in 0–255; division by 255 is already in the compiled network. The ONNX verification path uses NCHW values in 0–1. Double normalization would change predictions.

The model exposes ten raw heads: three box heads, three score heads, three per-can mask-coefficient heads and a shared prototype tensor. The Pi decoder applies the 0.50 confidence cutoff, box NMS at 0.70 IoU and native mask reconstruction. Masks return to the original crop coordinates before OpenCV samples label color. Host FLOAT32 outputs are dequantized INT8 results, not recovered original floating-point inference.

Both programs have masks and boxes. Windows draws the can contour with `findContours` / `drawContours`. The Pi currently draws a transparent mask fill and rectangle without that outline stroke. Fill is limited to the count ROI; boxes may extend into the context. Changing the outline display does not change segmentation or color analysis.

## Colors, identity and counting

HSV classification first samples the mask interior to reduce rim/finger/background contamination. Color conversion and erosion are restricted to each mask's bounding region; votes use only selected pixels. The ordinary check reads its evidence limits from `interior_sampling` in the color JSON: `min_pixels`, `min_coverage` and `min_dominance`. The shipped values are 25 matching pixels, 10% sampled coverage and 60% of the colored votes. Older profiles without this section use those compatibility defaults. Both the Windows settings loader and Pi pipeline load the section before calling the shared sampler. Regression tests compare the default check's labels and pixel diagnostics with the earlier full-image calculation when the fallback is disabled; separate tests verify that each JSON override changes the decision.

A white center label can leave colored strips outside the normal four-percent horizontal trim. If the original check returns unknown from insufficient pixels or coverage, a second check examines the outer 20% on the left and right of the can's bounding rectangle. Both bands stay inside the eroded mask and retain the top/bottom exclusions. At least one band needs 40 matching pixels, 10% coverage of that band's sampled mask and 80% dominance among its colored votes. Its winning color must appear as at least two matching pixels per row across 35% of the cropped can height. Either side can supply the evidence when the other is white. Coverage is checked per side; pooled colored votes must still meet 80% dominance. Two independently qualifying sides with different colors remain unknown. A mixed-color result from the original interior check is not overridden.

These fallback defaults are editable under `side_sampling` in the color JSON. Setting `enabled` to false leaves only the configured ordinary check. Older color files without this section use the new defaults. Diagnostics record `sampling_method`, the original evidence and side evidence when attempted. Silver tops, poor visibility and colors outside the calibrated HSV ranges can still leave a can unknown. Side sampling does not change the model, tracking or the two-of-five confirmation requirement. Its left/right bands assume an approximately upright can; sideways cans and production label artwork need camera trials.

The duplicate filter collapses nearly identical same-color masks within one image: at least 95% containment and a 0.60 minimum area ratio. It does not deduplicate a can across different images.

ByteTrack suggests raw tracker identities. Our physical-instance memory performs one-to-one association using motion, overlap, color and those hints. It reconnects short losses within 0.65 seconds and ten processed frames. It requires two matching known-color observations with a unique leading known color in the last five processed frame indices; motion predictions and missing frames do not add hits. Lower processed FPS makes that evidence arrive farther apart.

The active area is to the right of the left defect line. A confirmed instance actually seen there counts once. A 0.40-second grace period permits confirmation to finish in context after leaving the ROI. No packaging boundary crossing is required. We assume placement into the carton. Only continuously observed movement to the left defect side subtracts a counted can. A first appearance on the defect side is excluded; an ordinary disappearance or return elsewhere does not subtract.

The ledger stores cumulative counts, unique event IDs, reviews and a box number. It can exceed the target instead of hiding an overcount. Ready requires the exact recipe, no pending uncertainty and a short settling period. A color/identity conflict after admission requests review; the program does not automatically rewrite the old event. Acknowledging a review records manual verification, not a count correction.

## Configuration that takes effect

| Change | Location |
| --- | --- |
| Windows recipe | `--recipe RED,GREEN,BLUE` |
| Pi recipe and source rotation | Runtime JSON, selectable with `--runtime-config` |
| Windows rotation | Color JSON or `--rotate-180` / `--no-rotate-180` |
| ROI and defect position | View JSON; Windows O/D saves an ignored local copy |
| HSV ranges | Color JSON, selectable with `--color-config` |
| Ordinary color evidence limits | Color JSON `interior_sampling`, used by both Windows and Pi |
| White-label side fallback and evidence limits | Color JSON `side_sampling`, used by both Windows and Pi |
| Pi calibration capture/fitting/verification controls | `configs/calibration.json`, selectable with `--calibration-config` |
| Pi confidence / NMS thresholds | Runtime JSON `inference.conf` / `inference.iou` |
| Windows confidence / NMS thresholds | `windows/run.py` inference configuration |
| Two-of-five observations | `common/instance_memory.py`, `InstanceMemory.update()` |
| Identity reconnect limits | `InstanceMemory.__init__()` defaults |
| Context grace, defect behavior and settling | `common/pack_crossing.py` |

Some runtime JSON entries describe the frozen policy but are not passed as live controls. The Python defaults remain authoritative for confirmation and memory. The legacy color prototype has different settings and a different count policy; changing its `min_hits` does not affect this program.

Geometry/HSV/tracking/display edits do not require HEF compilation. New trained weights or network dimensions do. A new HEF must match both its sidecar identity and the candidate runtime's `model_sha256`. Keep changes in a candidate configuration and test them before replacing the shipped artifacts.

## Evidence and timing

Windows records images through a bounded background writer and encodes timed MP4s after the trial. The Pi writes optional JPEGs/PNGs in its synchronous loop. Its GUI draws at most 10 FPS by default, independently of analysis. Optional JPEG saving still draws/saves every analyzed frame; `--preview-fps 0` draws on every iteration. Both preserve actual observation times in JSON; repeated video display images are not new observations.

Hailo inference is one part of total latency. The Pi CPU still decodes masks, calculates HSV votes, associates identities and draws/saves. Camera-reported FPS is separate from actual capture delivery and processed FPS. Host timing excludes sensor exposure and existing driver queue age. See [validation](validation.md) for the measured modes rather than treating a TOPS rating as application FPS.

`--probe-camera` measures camera delivery without model loading, GUI, GPIO or image saving. Normal-run read intervals are limited by the processing loop, so they are not an independent camera benchmark. Metadata records the checkout entry point and loaded settings. `--config-dir` selects a station's three JSON files without copying or overwriting them.

## Registered colors and final results, December 1

The color JSON supplies the shared registry. Settings validates its names and separate hue ranges; sampling, physical-instance memory, ROI admission and the ledger use that same list. Recipes keep a zero target for unused registered colors so an unexpected can cannot disappear from the comparison. The HMI builds its recipe/count tables from the registry. History keeps complete expected/observed maps alongside the older RGB columns.

The touchscreen calibration engine reuses model ownership and the shared CalibrationSession while leaving pack counts empty. The camera-only probe precedes inference. Each calibration click identifies its displayed frame, with a bounded frame/mask cache preventing a newer image from replacing the selected patch. Collection and fresh verification are separate phases; only a passing saved profile becomes the UI's remembered selection. Explicit CLI color paths take priority.

Finish Box freezes the worker and saves its final snapshot before queuing a final indicator command. StackLights holds PASS/FAIL/REVIEW independently of ordinary pause updates. FAIL starts a monotonic buzzer deadline on BCM4; the worker services it while paused, with no two-second sleep. New Box clears the held indication, and cleanup writes all four outputs off before releasing them. See the [operator guide and file map](pi-color-and-alarm-guide.md).
