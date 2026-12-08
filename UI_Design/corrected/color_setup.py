"""Live color registration, collection and fresh verification on the Pi touchscreen.

The worker owns the camera and Hailo session. Setup uses the same masks and HSV
sampler as production, but never advances the carton ledger. A proposed profile
becomes active only after every calibrated color passes a fresh verification.

CS488 Capstone, Team 1.
"""

from dataclasses import asdict
import json
import time

import cv2
import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QListView,
    QMessageBox,
)
from vision_runtime import VisionEngine
from worker import CameraWorker
from branding import logo_label
from common.color_analysis import sample_colors
from common.color_calibration import CalibrationPolicy, save_profile
from common.color_registry import display_name
from common.geometry import restore_view
from common.instance_memory import context_area
from yardspi.calibration import CalibrationSession
from yardspi.camera import measure_delivery


class CalibrationEngine(VisionEngine):
    """Reuse model ownership and cleanup while replacing counting with setup.

    The worker calls prepare_camera, start, process and close in that order.
    Samples and verification belong to CalibrationSession; the inherited ledger
    remains empty. _shown keeps a published image and its matching mask together
    so a delayed touch cannot select pixels from a different camera frame.
    """

    calibrating = True

    def start(self, camera_info=None):
        """Open the normal backend, then prepare unsaved samples and verification."""
        super().start(camera_info)
        self.policy = CalibrationPolicy.load(self.calibration_path)
        self.session = CalibrationSession(json.loads(self.paths["colors"].read_text()), self.policy)
        self._shown = {}
        self._preview_id = 0
        self.saved_profile = None
        self._warm_until = time.monotonic() + self.policy.warmup_seconds
        self._camera_info = camera_info

    def prepare_camera(self, capture, camera_info):
        """Measure camera delivery before loading the model, using the setup policy."""
        policy = CalibrationPolicy.load(self.calibration_path)
        delivery = measure_delivery(capture, policy.probe_seconds, policy.warmup_seconds)
        return dict(camera_info, setup_delivery=delivery)

    def calibration_action(self, action, now):
        """Apply one queued operator action; display validation errors without closing.

        Clicks identify the displayed frame and its matching mask. Saving cannot run
        during collection or before fresh verification passes for every calibrated color.
        """
        try:
            if time.monotonic() < self._warm_until and not (
                isinstance(action, tuple) and action[0] == "register"
            ):
                raise ValueError("Let the camera warm up before collecting labels.")
            if isinstance(action, tuple):
                operation, value = action
                if operation == "register":
                    self.session.register_color(value)
                elif operation == "seed":
                    selected = (
                        self._shown.get(value.get("preview_id"))
                        if isinstance(value, dict)
                        else None
                    )
                    if selected is None:
                        raise ValueError(
                            "Wait for a camera preview, hold the can still and click its label again."
                        )
                    context, mask, origin, shape = selected
                    normalized = value["point"]
                    point = (
                        round(normalized[0] * shape[1]) - origin[0],
                        round(normalized[1] * shape[0]) - origin[1],
                    )
                    self.session.set_seed(context, mask, point)
            elif self.session.action(action, now) == "save":
                self.saved_profile = str(
                    save_profile(
                        self.root / "configs/local/color-profiles",
                        self.session.profile,
                        self.session.verification,
                        dict(
                            policy=asdict(self.policy),
                            fit=self.session.fit_report,
                            verification_attempts=self.session.attempts,
                            camera=self._camera_info,
                            model_sha256=self.config["model_sha256"],
                            source_rotation_180=self.config["rotate_180"],
                            view=self.pipeline.view,
                        ),
                        calibrated_colors=tuple(self.session.fit_report),
                    )
                )
        except (ValueError, OSError) as error:
            self.session.message = str(error)

    def snapshot(self, now=0.0):
        """Publish setup progress without presenting it as a counted carton."""
        self.lights.service()
        session = self.session
        return {}, dict(
            ready=True,
            colors=session.colors,
            phase=session.phase,
            target=session.target,
            active=session.active,
            message=session.message,
            can_save=session.can_save(),
            calibrated_colors=tuple(session.fit_report),
            saved_profile=self.saved_profile,
            preview_id=self._preview_id,
            delivery_fps=(self._camera_info or {})
            .get("setup_delivery", {})
            .get("delivered_fps", 0),
            processing_fps=(
                (len(self._times) - 1) / (self._times[-1] - self._times[0])
                if len(self._times) > 1 and self._times[-1] > self._times[0]
                else 0
            ),
            samples={name: len(value) for name, value in session.samples.items()},
            verification={name: item.summary() for name, item in session.verification.items()},
        )

    def process(self, frame, now, *, render=True, read_ms=0.0):
        """Collect or verify one visible can using the production context and sampler.

        Args:
            frame: Unrotated BGR camera image; orient applies station rotation.
            now: Seconds on the worker's monotonic session clock.
            render: Publish an overlay and matching click target only when due.
            read_ms: Worker interface parameter; setup does not log pack latency.
        Returns:
            Optional overlay, an empty event list, empty counts and setup progress.

        Zero or multiple eligible masks supply an unknown verification result.
        Model errors propagate to the worker for resource cleanup and UI reporting.
        """
        frame = self.orient(frame)
        roi = restore_view(self.pipeline.view, frame.shape[:2])
        x, y, width, height = roi
        cx, cy, cw, ch = context_area(
            roi, frame.shape[:2], self.config["tracking_context"]["padding_fraction"]
        )
        context = frame[cy : cy + ch, cx : cx + cw]
        masks, boxes, _ = self.backend.predict(context)
        eligible = [
            i
            for i, box in enumerate(boxes.xyxy)
            if x <= cx + (box[0] + box[2]) / 2 < x + width
            and y <= cy + (box[1] + box[3]) / 2 < y + height
        ]
        mask = masks[eligible[0]] if len(eligible) == 1 else None
        settings = self.session.settings or self.session.original_settings
        predicted = (
            sample_colors(context, [mask], settings)[0][0] if mask is not None else "unknown"
        )
        self._times.append(time.monotonic())
        self.session.observe(context, mask, predicted, now)
        overlay = None
        if render:
            self._preview_id += 1
            self._shown[self._preview_id] = (
                context.copy(),
                None if mask is None else mask.copy(),
                (cx, cy),
                frame.shape,
            )
            # One preview may be queued while the operator clicks the prior one.
            # Keep a bounded history and reject expired clicks instead of sampling
            # the wrong frame after the can or hand has moved.
            if len(self._shown) > 3:
                self._shown.pop(next(iter(self._shown)))
            overlay = frame.copy()
            cv2.rectangle(overlay, (x, y), (x + width, y + height), (0, 230, 255), 2)
            if mask is not None:
                tile = overlay[cy : cy + ch, cx : cx + cw]
                selected = mask.astype(bool)
                tile[selected] = (tile[selected] * 0.8 + np.array([0, 230, 255]) * 0.2).astype(
                    np.uint8
                )
            cv2.putText(overlay, predicted, (x, max(24, y + 24)), 0, 0.7, (255, 255, 255), 2)
        return overlay, [], *self.snapshot(now)


class PatchPreview(QLabel):
    """Map a touch on a letterboxed preview to normalized camera coordinates."""

    patch_selected = Signal(object)

    def mousePressEvent(self, event):
        """Ignore padding clicks and publish the selected point within the image."""
        pixmap = self.pixmap()
        if pixmap is None or pixmap.isNull():
            return
        left, top = (self.width() - pixmap.width()) / 2, (self.height() - pixmap.height()) / 2
        x, y = event.position().x() - left, event.position().y() - top
        if 0 <= x < pixmap.width() and 0 <= y < pixmap.height():
            self.patch_selected.emit((x / pixmap.width(), y / pixmap.height()))


class ColorSetupDialog(QDialog):
    """Guide the operator through collection, fitting, verification and Save & Use."""

    def __init__(self, hmi, new_color=None):
        """Create the setup screen after the production worker has released hardware."""
        super().__init__(hmi.window)
        self.setWindowTitle("Station color setup")
        available = self.screen().availableGeometry()
        self.resize(min(780, available.width() - 20), min(550, available.height() - 30))
        self.setStyleSheet(
            "QDialog {background:#0d2842;color:white;} QLabel {color:white;} "
            "QPushButton {background:#526D86;color:white;min-height:38px;font-size:15px;border-radius:5px;} "
            "QPushButton:disabled {background:#30445a;color:#a8b3bd;} "
            "QComboBox {background:white;color:#172B42;min-height:34px;font-size:17px;}"
        )
        self.saved_profile = None
        self.preview_id = 0
        self.new_color = new_color
        self.registered = False
        layout = QVBoxLayout(self)
        self.note = QLabel(
            "Opening camera. Show ONE can in the yellow area, then click its colored label. Collect one or more colors, then Fit."
        )
        self.note.setWordWrap(True)
        header = QHBoxLayout()
        header.addWidget(logo_label(self, 130, 44))
        header.addWidget(self.note, 1)
        layout.addLayout(header)
        self.preview = PatchPreview("Opening camera...")
        self.preview.setMinimumSize(320, 180)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background:#071724;color:white;")
        layout.addWidget(self.preview, 1)
        self.colors = QComboBox()
        # Use a styled list rather than the desktop theme's native popup menu.
        self.colors.setView(QListView(self.colors))
        self.colors.setStyleSheet(
            "QComboBox {background:#FFFFFF;color:#172B42;min-height:34px;"
            "font-size:17px;padding-left:10px;border:1px solid #8CA3B8;}"
            "QComboBox:disabled {background:#DCE6F0;color:#526D86;}"
        )
        self.colors.view().setStyleSheet(
            "QListView {background:#FFFFFF;color:#172B42;"
            "selection-background-color:#1765A8;selection-color:#FFFFFF;"
            "border:1px solid #8CA3B8;font-size:17px;outline:0;}"
            "QListView::item {background:#FFFFFF;color:#172B42;"
            "min-height:36px;padding:4px 10px;}"
            "QListView::item:selected {background:#1765A8;color:#FFFFFF;}"
            "QListView::item:hover {background:#DCE6F0;color:#172B42;}"
            "QListView::item:selected:hover {background:#1765A8;color:#FFFFFF;}"
        )
        layout.addWidget(self.colors)
        self.progress = QLabel()
        self.progress.setWordWrap(True)
        layout.addWidget(self.progress)
        controls = QHBoxLayout()
        self.buttons = {}
        for action, title in (
            ("collect", "Collect"),
            ("fit", "Fit"),
            ("verify", "Verify"),
            ("redo", "Recollect"),
            ("save", "Save && Use"),
        ):
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, value=action: self.worker.calibrate(value))
            self.buttons[action] = button
            controls.addWidget(button)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        controls.addWidget(cancel)
        layout.addLayout(controls)
        self.worker = CameraWorker(
            hmi.camera_settings,
            source=hmi.camera_source,
            vision_root=hmi.vision_root,
            backend=hmi.backend,
            model=hmi.model,
            vision_options=hmi.vision_options,
            engine_factory=CalibrationEngine,
        )
        self.colors.activated.connect(
            lambda index: self.worker.calibrate(self.colors.itemData(index))
        )
        self.preview.patch_selected.connect(
            lambda point: self.worker.calibrate(
                ("seed", dict(point=point, preview_id=self.preview_id))
            )
        )
        self.worker.frame_ready.connect(self.on_frame)
        self.worker.command_done.connect(
            lambda command, result: self.update_progress(result["metadata"])
        )
        self.worker.camera_error.connect(self.on_error)
        self.worker.start()

    def on_frame(self, frame, events, counts, metadata):
        """Show a bounded preview and the worker's current setup progress."""
        self.worker.preview_consumed()
        self.preview_id = metadata.get("preview_id", 0)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = QImage(
            rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format.Format_RGB888
        ).copy()
        self.preview.setPixmap(
            QPixmap.fromImage(image).scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio)
        )
        self.update_progress(metadata)

    def update_progress(self, metadata):
        """Keep every registered color visible, including its fresh verification result."""
        if self.new_color and not self.registered:
            self.registered = True
            self.worker.calibrate(("register", self.new_color))
        names = tuple(metadata.get("colors", ()))
        if tuple(self.colors.itemData(i) for i in range(self.colors.count())) != names:
            self.colors.clear()
            for name in names:
                self.colors.addItem(display_name(name), name)
        self.colors.setCurrentIndex(self.colors.findData(metadata.get("target")))
        self.note.setText(
            f"Camera-only: {metadata.get('delivery_fps', 0):.1f} FPS | Setup: {metadata.get('processing_fps', 0):.1f} FPS\n"
            + metadata.get("message", "")
        )
        verification = metadata.get("verification", {})
        self.progress.setText(
            " | ".join(
                f"{display_name(name)}: {metadata.get('samples', {}).get(name, 0)} samples"
                + (" / verified" if verification.get(name, {}).get("passed") else "")
                for name in names
            )
        )
        idle = not metadata.get("active")
        collecting = metadata.get("phase") == "collect"
        self.colors.setEnabled(idle)
        for action, button in self.buttons.items():
            button.setEnabled(
                idle
                and (
                    bool(metadata.get("can_save"))
                    if action == "save"
                    else collecting
                    if action in ("collect", "fit")
                    else not collecting
                    and metadata.get("target") in metadata.get("calibrated_colors", names)
                    if action == "verify"
                    else True
                )
            )
        if metadata.get("saved_profile"):
            self.saved_profile = metadata["saved_profile"]
            self.accept()

    def on_error(self, message):
        """Report a setup failure and leave the existing profile unchanged."""
        QMessageBox.warning(self, "Color Setup", message)
        self.reject()

    def done(self, result):
        """Release the camera/model before returning to the main screen."""
        if self.worker.stop():
            super().done(result)
        else:
            self.note.setText(
                "Camera is still closing. Wait a moment, then close this screen again."
            )
