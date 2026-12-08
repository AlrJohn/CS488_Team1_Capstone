"""Test color setup and final results with simulated camera/model adapters.

CS488 Capstone, Team 1.
"""

import csv
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import subprocess
import sys

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent, QPixmap
from PySide6.QtWidgets import QMessageBox, QFileDialog
from PySide6.QtWidgets import QInputDialog
from test_integration import station, app, modules, FakeCamera, FakeEngine
from main import HMI
from vision_runtime import VisionEngine
from recipe_store import load_recipes, save_recipes, validate_recipe
from history_store import save_box
from profile_store import use_profile, load_profile
from color_setup import CalibrationEngine, ColorSetupDialog, PatchPreview
from worker import CameraWorker
from common.settings import Settings


@pytest.fixture
def orange_profile(station):
    """Create a separate four-color profile, preserving the shipped examples."""
    path = station / "configs/four-colors.json"
    data = json.loads((station / "configs/colors.json").read_text())
    data["colors"]["orange"] = dict(hue=25, tolerance=7, saturation_min=100, value_min=25)
    path.write_text(json.dumps(data))
    return path


def test_recipe_profile_history_migration_and_export(
    app, station, orange_profile, tmp_path, monkeypatch
):
    """Keep a new color in recipes, restarted UI, migrated history and CSV export."""
    registry = tuple(Settings.from_dict(json.loads(orange_profile.read_text())).colors)
    recipe = validate_recipe(dict(Red=1, Orange=2), registry)
    path = tmp_path / "recipes.json"
    save_recipes(path, {"Four colors": recipe}, registry)
    assert load_recipes(path, dict(Red=4, Green=4, Blue=4), registry)["Four colors"] == recipe
    with pytest.raises(ValueError):
        validate_recipe(dict(Purple=1), registry)
    state = tmp_path / "station_state.json"
    assert load_profile(state) is None
    use_profile(state, orange_profile)
    assert load_profile(state) == orange_profile.resolve()
    history = tmp_path / "inspection_history.csv"
    history.write_text("Date,Time,Batch ID,Passed,Failed,Status\n01/01/2026,12:00,OLD,12,0,PASS\n")
    saved = save_box(history, "Four colors", recipe, dict(recipe, Orange=1))
    assert saved["Status"] == "FAIL" and saved["Failed"] == 1
    assert json.loads(saved["Expected JSON"])["Orange"] == 2
    assert history.with_suffix(".csv.bak").is_file()
    exported = tmp_path / "export.csv"
    monkeypatch.setattr(QMessageBox, "information", Mock())
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(exported), "CSV"))
    hmi = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    try:
        assert "orange" in hmi.registered_colors
        hmi.add_existing_color(hmi.existing_colors.findData("orange"))
        assert "Orange" in hmi.quantity_inputs
        hmi.quantity_inputs["Orange"].setValue(3)
        hmi.adjust("orange", -1)
        assert hmi.get_config()["Orange"] == 2
        hmi.show("history")
        hmi.history.table.selectRow(1)
        hmi.history.view_details()
        assert "Orange" in str(QMessageBox.information.call_args)
        hmi.history.export_history()
        rows = list(csv.DictReader(exported.open()))
        assert rows[0]["Batch ID"] == "OLD"
        assert json.loads(rows[1]["Observed JSON"])["Orange"] == 1
    finally:
        hmi.window.close()


def test_gui_saves_fail_then_commands_alarm(app, station, orange_profile, tmp_path, monkeypatch):
    """Command final FAIL only after its complete record has been saved."""
    monkeypatch.setattr(QMessageBox, "information", Mock())
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    hmi = HMI(
        windowed=True,
        vision_root=station,
        vision_options={"colors": orange_profile},
        data_dir=tmp_path,
    )
    try:
        hmi.show("run")
        hmi.camera = Mock()
        hmi.config = dict(Red=1, Green=0, Blue=0, Orange=2)
        hmi.counts = dict(Red=1, Green=0, Blue=0, Orange=1)
        hmi.model_ready = hmi.box_started = True
        hmi.pipeline_recipe = dict(hmi.config)
        hmi.last_metadata = dict(
            ready=True, recipe=dict(hmi.config), pack_ready=False, status="IN PROGRESS"
        )
        hmi.save_finished_box()
        hmi.camera.finish_result.assert_called_once_with("FAIL")
        record = list(csv.DictReader(hmi.history_file.open()))[-1]
        assert record["Status"] == "FAIL"
        assert json.loads(record["Observed JSON"])["Orange"] == 1
        hmi.last_metadata["final_result"] = "FAIL"
        hmi.update_run_state()
        assert hmi.find("run", "StatusLabel").text() == "FAIL"
        hmi.camera.finish_result.reset_mock()
        hmi.box_started = True
        monkeypatch.setattr("main.save_box", Mock(side_effect=OSError("disk full")))
        hmi.save_finished_box()
        hmi.camera.finish_result.assert_not_called()
        assert hmi.box_started
        assert "disk full" in str(QMessageBox.warning.call_args)
    finally:
        hmi.camera = None
        hmi.box_started = False
        hmi.window.close()


def test_calibration_engine_collect_fit_verify_save_and_production(station, tmp_path):
    """Register orange through the actual sampler, then count with the saved profile."""
    engine = CalibrationEngine(station, module_loader=modules, output=tmp_path / "setup")
    engine.start({"requested_fps": 60})
    engine._warm_until = 0
    try:
        engine.calibration_action(("register", "Orange"), 0)
        policy = engine.policy
        hues = {
            name: limits.hue for name, limits in engine.session.original_settings.colors.items()
        }
        hues["orange"] = 25
        for name, hue in hues.items():
            engine.calibration_action(name, 0)
            frame = cv2.cvtColor(
                np.full((140, 200, 3), (hue, 220, 180), np.uint8), cv2.COLOR_HSV2BGR
            )
            engine.process(frame, 0)
            engine.calibration_action(
                ("seed", dict(point=(0.62, 0.5), preview_id=engine.snapshot()[1]["preview_id"])), 0
            )
            assert name in engine.session.seeds
            engine.calibration_action("collect", 0)
            for index in range(policy.collection_frames):
                engine.process(frame, index * 0.2, render=index == 0)
            assert not engine.session.active
        engine.calibration_action("fit", 10)
        assert engine.session.phase == "verify"
        for name, hue in hues.items():
            engine.calibration_action(name, 10)
            engine.calibration_action("verify", 10)
            frame = cv2.cvtColor(
                np.full((140, 200, 3), (hue, 220, 180), np.uint8), cv2.COLOR_HSV2BGR
            )
            for index in range(policy.verification_frames):
                engine.process(frame, 10 + index * 0.2, render=False)
        assert engine.snapshot()[1]["can_save"]
        engine.calibration_action("save", 20)
        path = Path(engine.snapshot()[1]["saved_profile"])
        assert path.is_file() and not any(engine.pipeline.ledger.counts.values())
    finally:
        engine.close()
    production = VisionEngine(station, module_loader=modules, colors=path, recipe={"Orange": 1})
    production.start()
    try:
        production.process(frame, 0)
        production.process(frame, 0.03)
        counts, metadata = production.snapshot(0.6)
        assert counts["Orange"] == 1 and metadata["pack_ready"]
        assert production.preview(frame).shape == frame.shape
        production.pipeline.ledger.review("Check the carton", 0.61)
        production.acknowledge_review(0.62)
        assert not production.pipeline.ledger.reviews
        production.undo(0.63)
        assert production.snapshot(0.63)[0]["Orange"] == 0
        production.silence_alarm()
        assert production.snapshot(0.64)[0]["Orange"] == 0
        production.new_box(0.7)
        production.process(frame, 0.8)
        production.process(frame, 0.85)
        assert production.snapshot(1.3)[1]["pack_ready"]
        production.finish_result("PASS")
        production.pause(True)
        production.new_box(1.4)
        assert production.snapshot(1.4)[0]["Orange"] == 0
    finally:
        production.close()


def test_calibration_errors_do_not_save_or_count(station, tmp_path):
    """Early fitting and invalid patches remain correctable setup messages."""
    engine = CalibrationEngine(station, module_loader=modules, output=tmp_path / "setup")
    engine.start()
    try:
        engine.calibration_action("collect", 0)
        assert "warm up" in engine.session.message
        engine._warm_until = 0
        engine.calibration_action(("seed", (0.5, 0.5)), 0)
        assert "preview" in engine.session.message
        engine.calibration_action("fit", 0)
        assert engine.saved_profile is None
        engine.calibration_action(("register", "Red"), 0)
        assert "already registered" in engine.session.message
        red = cv2.cvtColor(np.full((140, 200, 3), (176, 220, 180), np.uint8), cv2.COLOR_HSV2BGR)
        blue = cv2.cvtColor(np.full((140, 200, 3), (116, 220, 180), np.uint8), cv2.COLOR_HSV2BGR)
        engine.process(red, 1)
        shown_id = engine.snapshot()[1]["preview_id"]
        engine.process(blue, 1.1)
        click = ("seed", dict(point=(0.62, 0.5), preview_id=shown_id))
        engine.calibration_action(click, 1.1)
        assert engine.session.seeds["red"]["hue"] == 176
        for now in (1.2, 1.3, 1.4):
            engine.process(blue, now)
        engine.calibration_action(click, 1.4)
        assert "click its label again" in engine.session.message
        assert len(engine._shown) == 3
    finally:
        engine.close()


def test_calibration_probe_and_clean_process_import(station, tmp_path, monkeypatch):
    """Setup imports before any production run and measures capture before inference."""
    measured = Mock(return_value={"delivered_fps": 60.0})
    monkeypatch.setattr("color_setup.measure_delivery", measured)
    engine = CalibrationEngine(station, module_loader=modules, output=tmp_path)
    capture = object()
    result = engine.prepare_camera(capture, {"requested_fps": 60})
    assert result["setup_delivery"]["delivered_fps"] == 60
    measured.assert_called_once_with(capture, 2.0, 2.0)
    assert engine.backend is None
    code = "import sys; sys.path.insert(0,sys.argv[1]); import color_setup; assert 'hailo_platform' not in sys.modules; assert 'gpiod' not in sys.modules"
    ui = Path(__file__).resolve().parents[1]
    completed = subprocess.run(
        [sys.executable, "-c", code, str(ui)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert completed.returncode == 0, completed.stderr


def test_setup_dialog_controls_and_click_mapping(app, station, tmp_path, monkeypatch):
    """Drive setup widgets with a fake worker; opening widgets never opens hardware."""
    fake = Mock()
    fake.stop.return_value = True
    monkeypatch.setattr("color_setup.CameraWorker", lambda *args, **kwargs: fake)
    hmi = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    dialog = ColorSetupDialog(hmi, "orange")
    try:
        metadata = dict(
            colors=("red", "green", "blue", "orange"),
            target="orange",
            phase="collect",
            active=None,
            message="Click the label",
            samples={"orange": 5},
            verification={},
        )
        dialog.on_frame(np.zeros((140, 200, 3), np.uint8), [], {}, metadata)
        fake.calibrate.assert_called_with(("register", "orange"))
        assert dialog.colors.count() == 4
        assert "Orange: 5" in dialog.progress.text()
        dialog.buttons["collect"].click()
        fake.calibrate.assert_called_with("collect")
        dialog.colors.activated.emit(0)
        fake.calibrate.assert_called_with("red")
        dialog.preview.patch_selected.emit((0.5, 0.5))
        fake.calibrate.assert_called_with(("seed", dict(point=(0.5, 0.5), preview_id=0)))
        metadata.update(phase="verify", can_save=True, verification={"orange": {"passed": True}})
        dialog.update_progress(metadata)
        assert dialog.buttons["save"].isEnabled()
        dialog.update_progress(dict(metadata, saved_profile="saved.json"))
        assert dialog.saved_profile == "saved.json" and fake.stop.called
        preview = PatchPreview()
        preview.resize(200, 160)
        preview.setPixmap(QPixmap(100, 100))
        selected = []
        preview.patch_selected.connect(selected.append)
        event = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(100, 80),
            QPointF(100, 80),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        preview.mousePressEvent(event)
        assert selected == [(0.5, 0.5)]
        preview.setPixmap(QPixmap())
        preview.mousePressEvent(event)
        fake.stop.return_value = False
        dialog.done(0)
        assert "still closing" in dialog.note.text()
        fake.stop.return_value = True
        monkeypatch.setattr(QMessageBox, "warning", Mock())
        dialog.on_error("Camera disconnected")
        assert "Camera disconnected" in str(QMessageBox.warning.call_args)
    finally:
        dialog.reject()
        hmi.window.close()


def test_worker_all_commands_run_on_owner_and_release_on_failure(app):
    """Run the owner loop synchronously to check command ordering and cleanup."""
    engine = FakeEngine()
    engine.finish_result = Mock()
    engine.silence_alarm = Mock()
    engine.calibration_action = Mock()
    engine.undo = Mock()
    engine.acknowledge_review = Mock()
    camera = FakeCamera()
    worker = CameraWorker(
        dict(frame_width=60, frame_height=40, camera_fps=60, preview_fps=0),
        engine_factory=lambda *args, **kwargs: engine,
        camera_opener=lambda *args: (camera, {}),
    )
    actions = [
        worker.start_box,
        lambda: worker.set_active(False),
        lambda: worker.set_active(True),
        worker.undo,
        lambda: worker.calibrate("verify"),
        worker.acknowledge_review,
        worker.freeze_box,
        lambda: worker.finish_result("FAIL"),
        worker.silence_alarm,
        worker.start_box,
    ]
    original_read = camera.read

    def read():
        """Queue the next operation between successive synthetic images."""
        if actions:
            actions.pop(0)()
        else:
            worker._stop.set()
        worker.preview_consumed()
        return original_read()

    camera.read = read
    worker.run()
    engine.finish_result.assert_called_once_with("FAIL")
    engine.silence_alarm.assert_called_once()
    engine.calibration_action.assert_called_once()
    engine.undo.assert_called_once()
    engine.acknowledge_review.assert_called_once()
    assert engine.resets == 1 and engine.closed and camera.released
    errors = []
    broken = CameraWorker(
        dict(frame_width=60, frame_height=40, camera_fps=60),
        engine_factory=lambda *args, **kwargs: FakeEngine(),
        camera_opener=lambda *args: (
            SimpleNamespace(read=lambda: (False, None), release=Mock()),
            {},
        ),
    )
    broken.camera_error.connect(errors.append)
    broken.run()
    assert "Camera stopped" in errors[0]


def test_hmi_recipe_creation_live_controls_and_station_error(app, station, tmp_path, monkeypatch):
    """Exercise operator navigation, recipe validation, pause and failure recovery."""
    monkeypatch.setattr(QMessageBox, "information", Mock())
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    worker = Mock()
    worker.stop.return_value = True
    worker.isRunning.return_value = True
    monkeypatch.setattr("main.CameraWorker", lambda *args, **kwargs: worker)
    hmi = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    try:
        hmi.show("configure")
        for control in hmi.quantity_inputs.values():
            control.setValue(0)
        hmi.save_config()
        assert "positive quantity" in str(QMessageBox.warning.call_args)
        hmi.adjust("red", 2)
        hmi.find("configure", "recipeNameInput").setText("Two reds")
        hmi.save_config()
        assert hmi.recipes["Two reds"]["Red"] == 2
        hmi.select_recipe()
        hmi.find("configure", "recipeNameInput").setText("Two reds")
        hmi.save_config()
        assert "unique" in str(QMessageBox.warning.call_args)
        hmi.start_run()
        worker.start.assert_called_once()
        metadata = dict(
            ready=True,
            recipe=dict(hmi.config),
            status="IN PROGRESS",
            pack_ready=False,
            reviews=[],
            backend="hailo",
            processed_fps=30,
        )
        frame = np.zeros((100, 160, 3), np.uint8)
        hmi.on_camera_frame(frame, [], dict.fromkeys(hmi.config, 0), metadata)
        assert hmi.finish_button.isEnabled()
        hmi.finish_box()
        worker.start_box.assert_called_once()
        hmi.on_worker_command(
            "start", dict(counts=dict.fromkeys(hmi.config, 0), metadata=metadata, active=True)
        )
        assert hmi.running and hmi.box_started
        hmi.tick()
        assert "00:00:01" in hmi.find("run", "RunTimerLabel").text()
        hmi.pause_run()
        worker.set_active.assert_called_with(False)
        hmi.on_worker_command("active", dict(counts=hmi.counts, metadata=metadata, active=False))
        hmi.undo()
        worker.undo.assert_called_once()
        hmi.on_worker_command("undo", dict(counts=hmi.counts, metadata=metadata, active=False))
        hmi.verify_box()
        worker.acknowledge_review.assert_called_once()
        hmi.on_worker_command("verify", dict(counts=hmi.counts, metadata=metadata, active=False))
        hmi.counts["Red"] = 1
        assert hmi.confirm_discard_box()
        hmi.wrong_can()
        hmi.on_camera_error("USB disconnected")
        assert not hmi.model_ready and not hmi.finish_button.isEnabled()
        hmi.box_started = False
        hmi.stop_run()
        assert hmi.current == "home" and hmi.camera is None
        hmi.show("run")
        hmi.navigate_back("home")
        assert hmi.current == "home"
        hmi.camera = worker
        worker.stop.return_value = False
        assert not hmi.stop_camera()
        worker.stop.return_value = True
        assert hmi.stop_camera()
    finally:
        hmi.camera = None
        hmi.box_started = False
        hmi.window.close()


def test_hmi_add_color_cancel_reject_and_verified_profile_reload(
    app, station, orange_profile, tmp_path, monkeypatch
):
    """A cancelled or invalid setup retains the station; a verified save updates every screen."""
    monkeypatch.setattr(QMessageBox, "information", Mock())
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("", False))
    hmi = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    try:
        hmi.configure_colors(True)
        assert "orange" not in hmi.registered_colors
        monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("Red", True))
        hmi.configure_colors(True)
        assert "already registered" in str(QMessageBox.warning.call_args)
        monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("Orange", True))
        dialog = SimpleNamespace(saved_profile=str(orange_profile), exec=Mock())
        monkeypatch.setattr("color_setup.ColorSetupDialog", lambda *args: dialog)
        hmi.configure_colors(True)
        assert "orange" in hmi.registered_colors
        assert "Orange" in hmi.config and hmi.config["Orange"] == 0
        assert hmi.vision_options["colors"] == orange_profile
        assert load_profile(hmi.profile_state) == orange_profile
        assert hmi.recipe_table.columnCount() == 1
        hmi.config["Orange"] = 3
        hmi.refresh_counts()
        assert hmi.count_table.item(3, 2).text() == "3"
    finally:
        hmi.window.close()


def test_clear_history_requires_confirmation_and_preserves_recipe_files(
    app, station, tmp_path, monkeypatch
):
    """Clearing saved boxes requires Yes and leaves unrelated local files intact."""
    hmi = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    try:
        recipe = dict(Red=1, Green=0, Blue=0)
        save_box(hmi.history_file, "Test", recipe, recipe)
        hmi.recipe_file.write_text("{}")
        hmi.history.load_history()
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
        hmi.history.clear_history()
        assert hmi.history_file.exists()
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
        hmi.history.clear_history()
        assert not hmi.history_file.exists() and hmi.recipe_file.exists()
        assert hmi.history.table.rowCount() == 0
    finally:
        hmi.window.close()


def test_gui_entry_point_passes_station_options_and_reports_setup_failure(monkeypatch):
    """The launch command forwards working Pi options and reports invalid startup."""
    import main as gui

    application = Mock()
    application.exec.return_value = 0
    monkeypatch.setattr(gui, "QApplication", lambda arguments: application)
    constructor = Mock()
    monkeypatch.setattr(gui, "HMI", constructor)
    assert (
        gui.main(
            [
                "--backend",
                "hailo",
                "--source",
                "0",
                "--gpio",
                "--gpio-active-low",
                "--buzzer-seconds",
                "1.5",
                "--camera-fps",
                "60",
            ]
        )
        == 0
    )
    options = constructor.call_args.kwargs
    assert options["vision_options"]["gpio_active_low"]
    assert options["vision_options"]["buzzer_seconds"] == 1.5
    assert options["camera_settings"]["camera_fps"] == 60
    constructor.side_effect = ValueError("Bad station profile")
    monkeypatch.setattr(QMessageBox, "critical", Mock())
    assert gui.main([]) == 1
    assert "Bad station profile" in str(QMessageBox.critical.call_args)


def test_recipe_rename_persists_and_rejects_invalid_names(app, station, tmp_path, monkeypatch):
    """Rename a selected recipe, retain quantities, and handle cancel/disk errors."""
    hmi = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    try:
        hmi.recipes["Original"] = dict(hmi.recipes["Station Recipe"])
        hmi.selected_recipe = "Original"
        hmi.populate_recipes()
        expected = dict(hmi.recipes["Original"])
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: (" Renamed ", True))
        hmi.rename_button.click()
        assert hmi.selected_recipe == "Renamed"
        assert "Original" not in hmi.recipes
        assert load_recipes(hmi.recipe_file, expected)["Renamed"] == expected
        for name, accepted in [("", True), ("Station Recipe", True), ("Cancelled", False)]:
            monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: (name, accepted))
            hmi.rename_recipe()
            assert hmi.selected_recipe == "Renamed"
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("Unsaved", True))
        monkeypatch.setattr("main.save_recipes", Mock(side_effect=OSError("disk full")))
        hmi.rename_recipe()
        assert hmi.selected_recipe == "Renamed"
        assert "Unsaved" not in hmi.recipes
        assert "disk full" in str(QMessageBox.warning.call_args)
    finally:
        hmi.window.close()
