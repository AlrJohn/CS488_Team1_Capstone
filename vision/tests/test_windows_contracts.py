"""Exercise the laptop runner without opening a camera or loading pickle weights.

CS488 Capstone, Team 1.
"""

from contextlib import nullcontext
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

VISION = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(VISION))
from common import torch_support, video
from common.geometry import Boxes
from common.settings import Settings
from common.pack_ledger import PackLedger
from common.pack_crossing import RoiCounter, left_defect_boundary
from common.recording import Trial


def import_file(name, path):
    """Import an entry point without running its main guard."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def laptop(monkeypatch):
    """Use the real laptop adapter with small fake tensor and YOLO interfaces."""
    torch = SimpleNamespace(cuda=SimpleNamespace(synchronize=Mock(), is_available=lambda: False))
    monkeypatch.setattr(torch_support, "setup", lambda: torch)
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=Mock()))
    detector = import_file("detector", VISION / "windows/detector.py")
    monkeypatch.setitem(sys.modules, "detector", detector)
    runner = import_file("windows_runner_test", VISION / "windows/run.py")
    return detector, runner


def tensor(array):
    """Expose the CPU/NumPy methods used by the model boundary."""
    result = SimpleNamespace()
    result.cpu = lambda: result
    result.numpy = lambda: array
    return result


def test_laptop_prediction_masks_deduplication_and_identity(laptop, tmp_path):
    """Validate identity before inference and keep mask pixels aligned with the input."""
    live, runner = laptop
    model_path = tmp_path / "can.pt"
    model_path.write_bytes(b"checkpoint")
    identity = dict(
        sha256=hashlib.sha256(model_path.read_bytes()).hexdigest(),
        task="segment",
        classes={"0": "can"},
    )
    model_path.with_suffix(".json").write_text(json.dumps(identity))
    assert live.verified_model(model_path)[1] == identity["sha256"]
    frame = np.full((100, 160, 3), (0, 0, 240), np.uint8)
    mask = np.zeros((2, 100, 160), np.uint8)
    mask[:, 20:80, 50:110] = 1
    result = SimpleNamespace(
        masks=SimpleNamespace(data=tensor(mask)),
        boxes=SimpleNamespace(
            data=tensor(np.array([[50, 20, 110, 80, 0.95, 0], [50, 20, 110, 80, 0.8, 0]]))
        ),
    )
    model = SimpleNamespace(predict=Mock(return_value=[result]))
    diagnostics = {}
    settings = Settings.load(VISION / "configs/colors.json")
    masks, boxes, labels, elapsed = live.predict(
        model, frame, settings, dict(device="gpu"), diagnostics=diagnostics, deduplicate_masks=True
    )
    assert len(masks) == 1 and labels == ["red"] and elapsed >= 0
    assert diagnostics["suppressed_duplicates"][0]["removed_detection"] == 1
    assert live.torch.cuda.synchronize.call_count == 2
    observed = [dict(color="red", track_id=1, xyxy_roi=[50, 20, 110, 80], confidence=0.95)]
    confirmed = {1: dict(color="red", observations=2)}
    recipe = dict(red=1, green=0, blue=0)
    for mode in (
        None,
        dict(target_color="red", declared_actual_count=1, best_stable_target_count=1),
    ):
        rendered = live.annotate(
            frame,
            [0, 0, 160, 100],
            masks,
            observed,
            confirmed,
            "READY",
            recipe,
            30,
            5,
            True,
            2,
            0.1,
            mode,
        )
        assert rendered.shape == (264, 960, 3)
    result.masks = None
    result.boxes.data = tensor(np.zeros((0, 6)))
    assert live.predict(model, frame, settings, dict(device="cpu"))[0].shape == (0, 100, 160)
    result.masks = SimpleNamespace(data=tensor(np.ones((1, 2, 2))))
    with pytest.raises(RuntimeError, match="align"):
        live.predict(model, frame, settings, dict(device="cpu"))
    identity["task"] = "detect"
    model_path.with_suffix(".json").write_text(json.dumps(identity))
    with pytest.raises(ValueError, match="segmenter"):
        live.verified_model(model_path)
    model_path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash"):
        live.verified_model(model_path)
    with pytest.raises(ValueError, match="local"):
        live.verified_model(tmp_path / "missing.pt")


def test_windows_saved_view_clicks_and_recording_summary(laptop, tmp_path, monkeypatch):
    """Restore validated geometry and retain the final carton state when a trial closes."""
    live, runner = laptop
    view = dict(normalized_xywh=[0, 0, 1, 1], defect_exit_x=0.1)
    roi, boundary = runner.restore_view(view, (100, 160))
    assert roi == [0, 0, 160, 100]
    for bad in ([0, 0, 0, 1], [0, 0, 2, 1], [0, 0, 0.1, 0.1]):
        with pytest.raises(ValueError):
            runner.restore_view(dict(view, normalized_xywh=bad), (100, 160))
    ui = dict(roi=roi, frame_shape=(100, 160), reject_boundary=boundary, calibrating=True)
    path = tmp_path / "view.json"
    runner.click_calibration(ui, path, False, cv2.EVENT_MOUSEMOVE, 20, runner.HEADER + 30, 0, None)
    assert not path.exists()
    runner.click_calibration(ui, path, False, cv2.EVENT_LBUTTONDOWN, -1, 0, 0, None)
    assert "inside" in ui["message"]
    runner.click_calibration(
        ui, path, False, cv2.EVENT_LBUTTONDOWN, 16, runner.HEADER + 30, 0, None
    )
    assert path.exists() and not ui["calibrating"]
    assert json.loads(path.read_text())["defect_exit_x"] == 0.1
    ledger = PackLedger()
    counter = RoiCounter((100, 160), ledger, reject_boundary=boundary)

    def start_trial(self, metadata, output_root, encoder):
        """Prepare only the file state needed to test the subclass summary contract."""
        self.path = tmp_path / "recording"
        self.path.mkdir()
        self.closed = False
        self.metadata = metadata

    def close_trial(self):
        """Represent successful source encoding before the carton summary is added."""
        self.closed = True
        (self.path / "summary.json").write_text("{}")

    monkeypatch.setattr(Trial, "__init__", start_trial)
    monkeypatch.setattr(Trial, "close", close_trial)
    monkeypatch.setattr(Trial, "add", Mock())
    monkeypatch.setattr(live, "encoder_executable", lambda: "ffmpeg")
    trial = runner.PackTrial(dict(dataset_role="evaluation"), ledger, counter)
    trial.add(None, None, dict(timestamp_seconds=0.5))
    trial.close()
    trial.close()
    summary = json.loads((trial.path / "summary.json").read_text())
    assert summary["pack_evaluation"]["counts"] == ledger.counts
    assert (trial.path / "pack-events.json").is_file()


def test_windows_runner_camera_controls_and_cleanup(laptop, tmp_path, monkeypatch):
    """Run setup, picks, Undo, review and two boxes through the actual laptop loop."""
    live, runner = laptop
    model = tmp_path / "can.pt"
    model.write_bytes(b"model")
    model.with_suffix(".json").write_text(
        json.dumps(dict(sha256=live.digest(model), task="segment", classes={"0": "can"}))
    )
    camera = SimpleNamespace(
        read=lambda: (True, np.full((200, 320, 3), (0, 0, 240), np.uint8)),
        release=Mock(),
        getBackendName=lambda: "fake",
    )
    monkeypatch.setattr(live, "open_source", lambda *args: (camera, True))
    monkeypatch.setattr(live, "YOLO", Mock())

    def predict(model, frame, settings, config, **kwargs):
        """Supply one can mask while keeping production tracking and color rules real."""
        h, w = frame.shape[:2]
        masks = np.zeros((1, h, w), np.uint8)
        masks[:, h // 4 : 3 * h // 4, w // 2 : 3 * w // 4] = 1
        diagnostics = kwargs.get("diagnostics")
        if diagnostics is not None:
            diagnostics.update(
                color_analysis=[{}],
                color_ms=1,
                deduplication_ms=0,
                suppressed_duplicates=[],
                retained_detection_indices=[0],
            )
        return (
            masks,
            Boxes([[w // 2, h // 4, 3 * w // 4, 3 * h // 4, 0.95, 0]], (h, w)),
            ["red"],
            1.0,
        )

    monkeypatch.setattr(live, "predict", predict)
    trials = []

    def new_trial(metadata, ledger, counter, **kwargs):
        """Retain frame records and close calls for each completed box."""
        trial = SimpleNamespace(add=Mock(), close=Mock(), metadata=metadata)
        trials.append(trial)
        return trial

    monkeypatch.setattr(runner, "PackTrial", new_trial)
    for name in ("namedWindow", "resizeWindow", "setMouseCallback", "imshow", "destroyAllWindows"):
        monkeypatch.setattr(cv2, name, Mock())
    monkeypatch.setattr(cv2, "getWindowProperty", lambda *args: 1)
    monkeypatch.setattr(cv2, "selectROI", lambda *args, **kwargs: (0, 0, 320, 200))
    keys = iter(map(ord, "p  uadn copdq"))
    monkeypatch.setattr(cv2, "waitKey", lambda *args: next(keys))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            runner.__file__,
            "--model",
            str(model),
            "--output-root",
            str(tmp_path / "runs"),
            "--view-config",
            str(tmp_path / "view.json"),
        ],
    )
    runner.main()
    assert trials and trials[0].add.call_count >= 4 and trials[0].close.called
    camera.release.assert_called_once()
    cv2.destroyAllWindows.assert_called_once()


def test_ffmpeg_fallback_and_missing_encoder(monkeypatch):
    """Try PATH only when the bundled encoder package is unavailable."""
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", None)
    monkeypatch.setattr(video.shutil, "which", lambda name: "ffmpeg")
    assert video.encoder_executable() == "ffmpeg"
    monkeypatch.setattr(video.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="FFmpeg"):
        video.encoder_executable()
