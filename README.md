# Yards Brewing Variety-Pack Inspection

CS488 Capstone Project, Team 1

Penn State Abington

Industry partner: Yards Brewing Company

We are working with Yards Brewing Company to reduce errors in their variety-pack packaging process. Our goal is to check that each carton receives the correct varieties and quantities of cans, so an incorrect mix can be caught before the carton is finished.

Yards produces individual beer varieties separately, then brings them together at a manual variety-pack station. Workers open the original cases, place each variety in its own conveyor lane, select the cans, and load them into reused cartons. The common configuration we have been working with is three varieties with four cans each, for a total of twelve cans. Because the combinations can change, our system needs to support different required colors and quantities.

## Our current approach

We initially explored automating can dispensing and carton loading with gates, sensors, guides, and a pusher. Through our research and visits to Yards, we developed those ideas further and tested a simplified gate mechanism on a toy conveyor. We have since narrowed our current scope to camera verification and operator alerts before manual packing. Our [earlier designs](archive/old-design/README.md) show how we arrived at this direction.

We use a trained can-instance segmentation model, OpenCV color analysis and a cumulative count for one carton. We assume that confirmed cans in the active camera area go into the carton, and subtract a counted can only when we observe it crossing the separate left defect line. Carton placement itself is not verified.

Our camera prototype runs on a Windows laptop and on a Raspberry Pi 5 with a Hailo-8 AI HAT+ 26 TOPS. We use a global-shutter USB camera and a controlled pickup view. The Windows program runs the model through PyTorch; the Pi runs a compiled Hailo model and performs the remaining image analysis in Python/OpenCV.

The Pi application connects the inspection to our touchscreen and red, yellow and green stack light. Green follows the complete recipe and ready decision, yellow means setup or counting, and red calls for a count check. The software also supports a timed failed-box buzzer on BCM4 when connected; physical output still needs to be checked on the station. Our current prototype is assembled and ready for the next testing phase.

```mermaid
flowchart TD
    A[Can pickup area] --> B[Global-shutter camera and controlled lighting]
    B --> C[Can masks, color, tracking and carton count]
    R[Configurable recipe] --> C
    C --> D[Touchscreen, preview and inspection history]
    C --> E[Red, yellow and green stack light]
```

Our [technical and functional requirements](docs/requirements/New%20Technical%20Requirements%20%26%20Functional%20Requirements.docx) explain the expected behavior, and our [software and defect requirements](docs/design/Software%20and%20Defect%20Requirements.docx) describe how we plan to process the images and identify an incorrect pack.

## Camera software

The [software overview](vision/README.md) separates the [Windows counter](vision/windows/README.md), [Raspberry Pi terminal counter](vision/pi/README.md) and [integrated touchscreen application](UI_Design/corrected/README.md). A fresh checkout includes the two selected model files, example configuration and setup instructions. Our private recordings and experiment folders stay local.

The [development history](vision/docs/development-history.md) records the progression from HSV regions to can masks, fine-tuning, temporal counting and Hailo deployment. The [architecture guide](vision/docs/architecture.md) identifies the code for each stage. Our [test plan](vision/docs/testing.md) and [validation notes](vision/docs/validation.md) distinguish controlled results from the production checks still needed.

## Team update - December 8, 2026

The latest touchscreen changes are on `main`:

- **Calibrate just one color:** open **Configure Batch > Create New > Calibrate Colors**, choose a color, click its colored label, and press **Collect**. Then **Fit > Verify > Save & Use** without collecting the other colors. Collect more colors before Fit if needed. Uncollected colors keep their saved ranges; every collected color must pass fresh verification. Newly added colors also require collection and verification.
- **Rename a custom recipe:** open **Configure Batch**, select the saved recipe, and press **Rename**. Enter a nonempty, unique name. Quantities stay the same and the name persists across restarts. **Station Recipe** can also be edited, renamed or deleted; it uses the station configuration only as its initial default.
- **Manage existing recipes:** the list shows names only, with color quantities below when selected. **Edit Recipe** changes its name/colors/quantities; **Delete Recipe** removes it after confirmation. Changes persist after restart, including edits/deletion of Station Recipe.
- **Recipe color controls:** new recipes start empty. Use **Add existing color...** beside **Add New Color**, and **Remove** on a row to exclude it from just that recipe. **Delete Color** beside **Calibrate Colors** lists affected recipes before confirmation, then removes the color from the system and those recipes. Recipes left empty must be edited before they can run. See the [recipe color instructions](UI_Design/corrected/README.md#choose-colors-for-a-new-recipe).
- **History controls:** View Details, Export Report and Clear History now open dialogs on the main window. Details tolerate damaged color fields, CSV export protects the source history, and clearing still requires confirmation. See the [history instructions](UI_Design/corrected/README.md#inspection-history-controls).
- **Box-artwork filtering is on hold:** the experimental filter for printed cans on a carton is not included in the shared application. Do not assume printed cans will be excluded from counts. Live accuracy, false rejections of real cans, and Pi performance have not been established.

To update the station, close the running application and check `git status --short` first. Preserve local edits using the [Pi update guide](vision/pi/UPDATING.md), then run `git pull --ff-only` from the repository root. Start `UI_Design/corrected/main.py` using the station's existing environment and launch arguments. Keep local calibration; do not replace it with repository defaults. These two changes require no new model or dependencies in an already working touchscreen installation.

The calibration and recipe changes passed **53 automated tests plus 9 subtests**, and lint checks passed. These were software checks using simulated inputs; a live Pi/camera check is still needed. Before the next demonstration, calibrate one color and confirm the others are retained, rename a custom recipe and reopen the app, then run a known pack and compare the counts with actual cans. See the [touchscreen instructions](UI_Design/corrected/README.md) and [color setup guide](vision/docs/pi-color-and-alarm-guide.md).

## Where we are now

We have completed the initial research, trained and adapted a small can model, and connected the Pi counter to the touchscreen and stack light. Development testing has included complete packs, lighting changes, calibration, duplicate detections and defect removal. We are moving into verification and testing with this implementation as our baseline.

Our next steps are to:

- Repeat complete packs with singles, pairs and four-can groups at the observed production pickup speed.
- Check camera placement, lighting and defect removal across operators and label poses.
- Measure throughput without diagnostic image saving and investigate identity/color failures that recur.
- Check the integrated touchscreen, history and physical lights during complete packing sequences.
- Complete assigned test cases and evaluate the installed station at Yards.

Our [timing notes](vision/docs/validation.md) identify the hardware and recording mode for each measurement. The design documents and [October presentation](presentations/Module%202%20Progress%20Report%20Team%201.pptx) remain part of the project record.

## Project files

| Section | What we keep here |
|---|---|
| [docs/requirements](docs/requirements/README.md) | Our current inspection requirements and the questions we used during discovery |
| [docs/design](docs/design/README.md) | Software and defect requirements, bill of materials, and timing/performance work |
| [docs/research](docs/research/README.md) | Research into Yards' processes, camera options, and possible solutions |
| [docs/meetings/yards](docs/meetings/yards/README.md) | Questions, notes, and transcripts from our meetings and visits |
| [docs/meetings/scrum](docs/meetings/scrum/README.md) | Our weekly progress, plans, blockers, and retrospectives |
| [docs/team](docs/team/README.md) | Our team contract and meeting availability |
| [docs/templates](docs/templates/README.md) | The blank template we use for scrum logs |
| [presentations](presentations/README.md) | Our progress presentations and presentation feedback |
| [vision](vision/README.md) | Current Windows/Pi counters, shared implementation, selected models, setup, tests and development history |
| [UI_Design/corrected](UI_Design/corrected/README.md) | Touchscreen application, Designer pages, can images and integration tests |
| [media](media/README.md) | Photos and audio from our research and visits to Yards |
| [media/videos](media/videos/README.md) | Links to the videos from our October 7 visit |
| [archive/old-design](archive/old-design/README.md) | Our earlier mechanical and controls designs |

We keep the larger videos in our shared OneDrive folder, with links in the [video index](media/videos/README.md). Access requires the team's existing Penn State/OneDrive permissions. Our [meeting notes and transcripts](docs/meetings/yards/README.md) provide a written reference for those discussions.

For development, start with the [file map](vision/docs/architecture.md), [coding conventions](vision/docs/coding-conventions.md), [software list](vision/docs/software.md) and [deployment checklist](vision/docs/deployment.md). Our [Module 3 checklist](vision/docs/module-3.md) connects these files to the presentation requirements.

## Team

- Jonathan Alavez Reyes
- Faahil Ali
- Liya Aji
- Margaret Decker
- Sabrina Abdukadirova
