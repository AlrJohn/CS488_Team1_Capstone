"""Load and connect the touchscreen pages to the Pi inspection worker.

CS488 Capstone, Team 1.
"""

import sys
import json
import argparse
from pathlib import Path
from PySide6.QtCore import QDir, QFile, QTimer, Qt, QObject, Slot
from PySide6.QtUiTools import QUiLoader
from PySide6.QtGui import QColor, QPainter, QPixmap, QImage, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QPushButton,
    QLabel,
    QCheckBox,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QLineEdit,
    QSpinBox,
    QComboBox,
    QDialog,
    QInputDialog,
    QHeaderView,
    QMainWindow,
    QStackedWidget,
    QGraphicsView,
    QGraphicsScene,
    QFrame,
    QAbstractItemView,
)
from widget import InspectionHistory
from worker import CameraWorker
from history_store import save_box
from profile_store import load_profile, use_profile, delete_color, recipe_path
from branding import logo_label, style_color_combo
from recipe_store import load_recipes, save_recipes, validate_recipe
from vision_runtime import VISION_ROOT, configuration_paths, display_colors, inspection_status

from common.settings import Settings
from common.color_registry import display_name, color_id

BASE = Path(__file__).resolve().parent


class FittedPage(QGraphicsView):
    """Keep Designer coordinates intact; fit the entire page to the display."""

    def __init__(self, content, width=800, height=600):
        """Embed the Designer page on a fixed canvas that fits the available display."""
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setBackgroundBrush(QColor("#05253e"))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        self.scene_obj = QGraphicsScene(self)
        self.setScene(self.scene_obj)
        content.setFixedSize(width, height)
        self.proxy = self.scene_obj.addWidget(content)
        self.content = content
        self.scene_obj.setSceneRect(0, 0, width, height)

    def resizeEvent(self, event):
        """Refit the page after a resize; retain Qt's required callback name."""
        super().resizeEvent(event)
        self.fitInView(self.scene_obj.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)


def arrange_home(content):
    """Center the logo, heading and buttons on the 800 x 600 canvas."""
    logo = logo_label(content, 210, 71)
    logo.move(295, 16)
    logo.show()
    title = content.findChild(QLabel, "label")
    subtitle = content.findChild(QLabel, "label_2")
    if title:
        title.setGeometry(80, 98, 640, 45)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            "color:white; font-size:32px; font-weight:bold; background:transparent;"
        )
    if subtitle:
        subtitle.setGeometry(80, 145, 640, 28)
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("color:#bdd1e0; font-size:15px; background:transparent;")
    for i, (button_name, caption_name) in enumerate(
        (
            ("ProductionRunButton", "label_3"),
            ("ConfigureButton", "label_4"),
            ("InspectionButton", "label_5"),
        )
    ):
        y = 187 + i * 116
        button = content.findChild(QPushButton, button_name)
        caption = content.findChild(QLabel, caption_name)
        if button:
            button.setGeometry(175, y, 450, 94)
            button.setStyleSheet(
                button.styleSheet()
                + "QPushButton { font-size: 24px; font-weight: bold; border-radius: 12px; padding-bottom: 18px; }"
            )
        if caption:
            caption.setGeometry(190, y + 57, 420, 24)
            caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
            caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            caption.setStyleSheet("color:white; background:transparent; font-size:14px;")
            caption.raise_()


def arrange_header(content, page):
    """Reserve separate header space for the logo, title and Back to Home."""
    logo = logo_label(content)
    logo.move(10, 10)
    logo.show()
    title_name, subtitle_name = (
        ("TitleLabel", "SubtitleLabel") if page == "run" else ("titleLabel", "subtitleLabel")
    )
    title = content.findChild(QLabel, title_name)
    subtitle = content.findChild(QLabel, subtitle_name)
    if title:
        title.setGeometry(175, 10, 435, 34)
        title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        title.setStyleSheet("color:white;font-size:24px;font-weight:bold;background:transparent;")
    if subtitle:
        subtitle.setGeometry(175, 46, 435, 25)
        subtitle.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        subtitle.setStyleSheet("color:#B8C9D9;font-size:16px;background:transparent;")


class StationWindow(QMainWindow):
    """Keep the camera worker alive until its hardware has closed safely."""

    def closeEvent(self, event):
        """Accept a window close only after the worker releases its hardware."""
        if self.shutdown_handler():
            event.accept()
        else:
            event.ignore()


class HMI(QObject):
    """Update widgets on Qt's main thread using snapshots from the camera worker."""

    def __init__(
        self,
        camera_source=None,
        vision_root=None,
        backend="hailo",
        model=None,
        vision_options=None,
        camera_settings=None,
        data_dir=None,
        windowed=False,
    ):
        """Load the Designer pages, station settings and controls without starting a box."""
        super().__init__()
        self.camera_settings = json.loads((BASE / "station_settings.json").read_text())
        self.camera_settings.update(camera_settings or {})
        self.vision_root = Path(vision_root).expanduser().resolve() if vision_root else VISION_ROOT
        self.vision_options = dict(vision_options or {})
        self.local_dir = Path(data_dir) if data_dir else BASE / "local"
        self.profile_state = self.local_dir / "station_state.json"
        if not self.vision_options.get("colors"):
            saved_profile = load_profile(self.profile_state)
            if saved_profile:
                self.vision_options["colors"] = saved_profile
        self.history_file = self.local_dir / "inspection_history.csv"
        self.recipe_file = recipe_path(self.profile_state, self.local_dir / "recipes.json")
        self.editing_recipe = None
        self.windowed = windowed
        self.box_started = False
        self._finishing = False
        self._command_pending = False
        self.last_metadata = {}
        self.backend = backend
        self.model = model
        self.model_ready = False
        self.pipeline_recipe = None
        self.pipeline_status = ""
        self.framing_warning = ""
        self.detection_message = ""
        self.camera_source = (
            camera_source if camera_source is not None else self.camera_settings["camera_source"]
        )
        self.camera = None
        self.counts = dict.fromkeys(getattr(self, "config", {"Red": 0, "Green": 0, "Blue": 0}), 0)
        self.completed_packs = 0
        self.loader = QUiLoader()
        # Resolve Designer images beside the .ui files, regardless of launch folder.
        self.loader.setWorkingDirectory(QDir(str(BASE)))
        self.pages = {}
        self.views = {}
        self.designer_windows = {}
        self.window = StationWindow()
        self.window.shutdown_handler = self.shutdown
        self.window.setWindowTitle("Can Inspection System")
        self.window.resize(1066, 800)
        self.exit_shortcut = QShortcut(QKeySequence("Esc"), self.window)
        self.exit_shortcut.activated.connect(self.window.close)
        self.stack = QStackedWidget()
        self.window.setCentralWidget(self.stack)
        for key, filename in [
            ("home", "home.ui"),
            ("configure", "configure.ui"),
            ("recipes", "recipeScreen.ui"),
            ("run", "runScreen.ui"),
        ]:
            file = QFile(str(BASE / filename))
            if not file.open(QFile.ReadOnly):
                raise RuntimeError(f"Cannot open {filename}")
            designer_window = self.loader.load(file)
            file.close()
            if designer_window is None:
                raise RuntimeError(f"Cannot load {filename}: {self.loader.errorString()}")
            self.designer_windows[key] = designer_window
            content = designer_window.takeCentralWidget()
            if content is None:
                raise RuntimeError(f"{filename} has no central widget")
            content.setParent(None)
            self.pages[key] = content
            if key == "home":
                arrange_home(content)
            else:
                arrange_header(content, key)
            view = FittedPage(content)
            self.views[key] = view
            self.stack.addWidget(view)
        self.history = InspectionHistory(history_file=self.history_file, dialog_parent=self.window)
        self.history.setMinimumSize(0, 0)
        self.history.back_button.clicked.disconnect()
        self.history.back_button.clicked.connect(lambda: self.show("home"))
        self.history_view = FittedPage(self.history, 1200, 850)
        self.stack.addWidget(self.history_view)
        paths = configuration_paths(
            self.vision_root,
            **{
                key: self.vision_options.get(key)
                for key in ("config_dir", "runtime", "colors", "view")
            },
        )
        runtime = json.loads(paths["runtime"].read_text(encoding="utf-8"))
        self.color_path = paths["colors"]
        self.registered_colors = tuple(
            Settings.from_dict(json.loads(self.color_path.read_text())).colors
        )
        self.recipes = load_recipes(
            self.recipe_file, runtime["expected_recipe"], self.registered_colors
        )
        self.selected_recipe = next(iter(self.recipes), None)
        self.config = self.recipes.get(self.selected_recipe, {}).copy()
        self.counts = dict.fromkeys(self.config, 0)
        self.running = False
        self.elapsed = 0
        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)

        self.bind("home", "ProductionRunButton", self.start_run)
        self.bind("home", "ConfigureButton", lambda: self.show("recipes"))
        self.bind("home", "InspectionButton", lambda: self.show("history"))

        self.bind("configure", "cancelButton", lambda: self.show("recipes"))
        self.bind("configure", "saveButton", self.save_config)
        self.bind("recipes", "cancelButton", lambda: self.show("home"))
        self.bind("recipes", "runButton", self.start_run)
        self.bind("recipes", "createNewButton", self.new_recipe)
        self.rename_button = QPushButton("Rename", self.pages["recipes"])
        self.rename_button.setObjectName("renameRecipeButton")
        self.rename_button.setGeometry(330, 450, 110, 45)
        for name, x in (("cancelButton", 30), ("createNewButton", 150), ("runButton", 530)):
            width = 230 if name == "runButton" else 170 if name == "createNewButton" else 110
            self.find("recipes", name, QPushButton).setGeometry(x, 450, width, 45)
        self.rename_button.setStyleSheet(
            "QPushButton {background:#526D86;color:white;border-radius:5px;font-size:16px;}"
            "QPushButton:disabled {background:#30445a;color:#a8b3bd;}"
        )
        self.rename_button.clicked.connect(self.rename_recipe)
        self.rename_button.show()
        self.edit_recipe_button = QPushButton("Edit Recipe", self.pages["recipes"])
        self.delete_recipe_button = QPushButton("Delete Recipe", self.pages["recipes"])
        for button, x, callback in (
            (self.edit_recipe_button, 30, self.edit_recipe),
            (self.delete_recipe_button, 220, self.delete_recipe),
        ):
            button.setGeometry(x, 505, 180, 43)
            button.setStyleSheet(self.rename_button.styleSheet())
            button.clicked.connect(callback)
            button.show()
        self.bind("run", "StopButton", self.stop_run)
        self.bind("run", "PauseButton", self.pause_run)
        self.bind("run", "WrongCanPopupButton", self.wrong_can)

        self.recipe_table = self.find("recipes", "recipeTable", QTableWidget)
        if self.recipe_table:
            self.recipe_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.recipe_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.recipe_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.recipe_table.horizontalHeader().setSectionResizeMode(
                QHeaderView.ResizeMode.Stretch
            )
            self.recipe_table.verticalHeader().setVisible(False)
            self.recipe_table.setStyleSheet(
                "QTableWidget {background:#F2F6FA;color:#172B42;"
                "selection-background-color:#3478B8;selection-color:white;}"
                "QHeaderView::section {background:#C9D8E6;color:#102B45;padding:6px;}"
            )
            self.recipe_table.itemSelectionChanged.connect(self.select_recipe)
        if self.find("configure", "recipeNameInput", QLineEdit) is None:
            recipe_name = QLineEdit(self.pages["configure"])
            recipe_name.setObjectName("recipeNameInput")
            recipe_name.setPlaceholderText("Recipe name (optional)")
            recipe_name.setGeometry(72, 421, 546, 43)
            recipe_name.setStyleSheet(
                "background:#DCE6F0;color:#172B42;border-radius:6px;padding:8px;font-size:16px;"
            )
            recipe_name.show()
        self.add_back_button("configure", "Back to Home", "home")
        self.add_back_button("recipes", "Back to Home", "home")
        self.add_back_button("run", "Back to Home", "home")
        self.setup_camera_panel()
        self.setup_color_controls()
        self.update_total()
        self.populate_recipes()
        self.show("home")

    def find(self, page, name, kind=QWidget):
        """Find a named Designer widget on the requested page."""
        return self.pages[page].findChild(kind, name)

    def bind(self, page, name, callback):
        """Connect a named button to its action, ignoring Qt's checked argument."""
        button = self.find(page, name, QPushButton)
        if button:
            button.clicked.connect(lambda checked=False, action=callback: action())

    def add_back_button(self, page, title, destination):
        """Add the page's Back control and connect its destination."""
        content = self.pages[page]
        button = QPushButton(title, content)
        button.setObjectName("navigationBackButton")
        button.setGeometry(625, 12, 163, 47)
        button.setStyleSheet(
            "QPushButton {background:#526D86;color:white;border-radius:8px;font-size:14px;font-weight:bold;} QPushButton:hover {background:#6986A1;}"
        )
        button.raise_()
        button.show()
        button.clicked.connect(lambda checked=False, target=destination: self.navigate_back(target))

    def navigate_back(self, destination):
        """Leave a run only after discard confirmation and camera shutdown."""
        if self.current == "run":
            if not self.confirm_discard_box():
                return
            if not self.stop_camera():
                return
            self.timer.stop()
            self.running = False
        self.show(destination)

    def show(self, name):
        """Select a page, refresh its contents and show the station window."""
        if name == "history":
            self.history.load_history()
            destination = self.history_view
        else:
            if name == "recipes":
                self.populate_recipes()
            if name == "run":
                self.update_target()
            destination = self.views[name]
        self.current = name
        self.stack.setCurrentWidget(destination)
        if not self.window.isVisible():
            self.window.show() if self.windowed else self.window.showFullScreen()

    def setup_color_controls(self):
        """Separate recipe membership from the station's calibrated color registry."""
        panel = self.find("configure", "ConfigurationPanel")
        if panel:
            panel.hide()
        page = self.pages["configure"]
        self.color_table = QTableWidget(0, 3, page)
        self.color_table.setGeometry(40, 145, 720, 255)
        self.color_table.setHorizontalHeaderLabels(
            ["Recipe color", "Cans per box", "Recipe action"]
        )
        self.color_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.color_table.verticalHeader().hide()
        self.color_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.color_table.verticalHeader().setDefaultSectionSize(48)
        self.color_table.setStyleSheet(
            "QTableWidget {background:#F2F6FA;color:#172B42;} QHeaderView::section {background:#526D86;color:white;}"
        )
        self.color_table.show()
        total = self.find("configure", "totalLabel", QLabel)
        total.setParent(page)
        total.setGeometry(72, 470, 650, 28)
        total.show()
        self.existing_colors = QComboBox(page)
        self.existing_colors.setObjectName("existingRecipeColors")
        self.existing_colors.setGeometry(200, 90, 210, 43)
        style_color_combo(self.existing_colors)
        self.existing_colors.activated.connect(self.add_existing_color)
        self.existing_colors.show()
        self.populate_color_controls()
        for title, name, x, width, callback in (
            ("Add New Color", "addNewColorButton", 40, 150, lambda: self.configure_colors(True)),
            ("Calibrate Colors", "calibrateColorsButton", 420, 170, self.configure_colors),
            ("Delete Color", "deleteColorButton", 600, 160, self.delete_system_color),
        ):
            button = QPushButton(title, page)
            button.setObjectName(name)
            button.setGeometry(x, 90, width, 43)
            button.setStyleSheet("background:#526D86;color:white;border-radius:6px;font-size:16px;")
            button.clicked.connect(lambda checked=False, action=callback: action())
            button.show()

    def new_recipe(self):
        """Start a fresh recipe without changing saved recipes or color calibration."""
        self.editing_recipe = None
        self.populate_color_controls({})
        self.find("configure", "recipeNameInput", QLineEdit).clear()
        self.show("configure")

    def populate_color_controls(self, values=None):
        """Render only colors selected for this recipe, including selected zero targets."""
        if values is None:
            values = {name: amount for name, amount in self.config.items() if amount > 0}
        values = {
            name: value
            for name, value in values.items()
            if color_id(name) in self.registered_colors
        }
        self.quantity_inputs = {}
        self.color_table.setRowCount(0)
        self.color_table.setRowCount(len(values))
        for row, (label, value) in enumerate(values.items()):
            self.color_table.setItem(row, 0, QTableWidgetItem(label))
            amount = QSpinBox()
            amount.setRange(0, 999)
            amount.setStyleSheet(
                "QSpinBox {background:white;color:#172B42;font-size:22px;min-height:40px;padding-right:42px;} QSpinBox::up-button,QSpinBox::down-button {width:36px;}"
            )
            amount.setValue(value)
            amount.valueChanged.connect(self.update_total)
            self.color_table.setCellWidget(row, 1, amount)
            self.quantity_inputs[label] = amount
            remove = QPushButton("Remove")
            remove.setStyleSheet("background:#526D86;color:white;font-size:16px;min-height:38px;")
            remove.clicked.connect(lambda checked=False, name=label: self.remove_recipe_color(name))
            self.color_table.setCellWidget(row, 2, remove)
        self.existing_colors.clear()
        self.existing_colors.addItem("Add existing color...", None)
        for name in self.registered_colors:
            if display_name(name) not in self.quantity_inputs:
                self.existing_colors.addItem(display_name(name), name)
        self.existing_colors.setEnabled(self.existing_colors.count() > 1)
        self.update_total()

    def add_existing_color(self, index):
        """Add an already calibrated color to the draft without calibration."""
        name = self.existing_colors.itemData(index)
        if name is None:
            return
        values = {label: control.value() for label, control in self.quantity_inputs.items()}
        values[display_name(name)] = 1
        self.populate_color_controls(values)

    def remove_recipe_color(self, label):
        """Remove a draft row while retaining the color for detection and other recipes."""
        values = {
            name: control.value() for name, control in self.quantity_inputs.items() if name != label
        }
        self.populate_color_controls(values)

    def delete_system_color(self):
        """Confirm deleting a system color and removing it from the named recipes."""
        chooser = QInputDialog(self.window)
        chooser.setWindowTitle("Delete System Color")
        chooser.setLabelText("Choose the color to delete from the system:")
        chooser.setComboBoxItems([display_name(name) for name in self.registered_colors])
        chooser.setComboBoxEditable(False)
        style_color_combo(chooser.findChild(QComboBox))
        if chooser.exec() != QDialog.DialogCode.Accepted:
            return
        name = color_id(chooser.textValue())
        used_by = [
            title for title, recipe in self.recipes.items() if recipe.get(display_name(name), 0) > 0
        ]
        if len(self.registered_colors) <= 1:
            QMessageBox.warning(
                self.window, "Color Not Deleted", "Keep at least one registered color."
            )
            return
        affected = (
            "\nThis color is used in these recipes:\n"
            + "\n".join(used_by)
            + "\nIt will be removed from each. Empty recipes must be edited before running."
            if used_by
            else ""
        )
        if (
            QMessageBox.question(
                self.window,
                "Delete System Color",
                f"Delete {display_name(name)} and its calibration from the system? It will also leave the current draft.\n"
                "To exclude it only from this recipe, use Remove on its row instead." + affected,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        if not self.stop_camera():
            return
        values = {
            label: control.value()
            for label, control in self.quantity_inputs.items()
            if color_id(label) != name
        }
        try:
            path = delete_color(self.color_path, self.profile_state, name, self.recipes)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self.window, "Color Not Deleted", str(error))
            return
        self.color_path = path
        self.vision_options["colors"] = path
        self.registered_colors = tuple(color for color in self.registered_colors if color != name)
        self.recipe_file = recipe_path(self.profile_state, self.recipe_file)
        self.recipes = load_recipes(self.recipe_file, {}, self.registered_colors)
        self.config = self.recipes.get(self.selected_recipe, {}).copy()
        self.counts = dict.fromkeys(self.config, 0)
        self.populate_color_controls(values)
        self.populate_recipes()

    def configure_colors(self, add=False):
        """Run live setup, then retain the verified profile for this and later runs."""
        new_color = None
        if add:
            entered, accepted = QInputDialog.getText(
                self.window, "Add Color", "New label color name:"
            )
            if not accepted:
                return
            try:
                new_color = color_id(entered)
                if new_color in self.registered_colors:
                    raise ValueError("That color is already registered. Use Calibrate Colors.")
            except ValueError as error:
                QMessageBox.warning(self.window, "Color Name", str(error))
                return
        if not self.stop_camera():
            return
        from color_setup import ColorSetupDialog

        draft = {name: control.value() for name, control in self.quantity_inputs.items()}
        dialog = ColorSetupDialog(self, new_color)
        dialog.exec()
        if dialog.saved_profile:
            try:
                use_profile(self.profile_state, dialog.saved_profile)
                self.color_path = Path(dialog.saved_profile)
                self.vision_options["colors"] = self.color_path
                self.registered_colors = tuple(
                    Settings.from_dict(json.loads(self.color_path.read_text())).colors
                )
                self.recipes = {
                    name: validate_recipe(recipe, self.registered_colors, allow_empty=True)
                    for name, recipe in self.recipes.items()
                }
                self.config = self.recipes.get(self.selected_recipe, {}).copy()
                self.counts = dict.fromkeys(self.config, 0)
                if new_color:
                    draft[display_name(new_color)] = 1
                self.populate_color_controls(draft)
                self.populate_recipes()
                self.update_total()
                QMessageBox.information(
                    self.window,
                    "Profile Ready",
                    "Profile saved. Select a recipe and open Production Run to test it.",
                )
            except (OSError, ValueError) as error:
                QMessageBox.warning(self.window, "Profile Not Selected", str(error))

    def adjust(self, color, delta):
        """Change one displayed quantity without allowing a negative amount."""
        control = self.quantity_inputs[display_name(color)]
        control.setValue(control.value() + delta)

    def get_config(self):
        """Read quantities for every registered color from the recipe table."""
        return {
            display_name(name): self.quantity_inputs[display_name(name)].value()
            if display_name(name) in self.quantity_inputs
            else 0
            for name in self.registered_colors
        }

    def update_total(self, *_):
        """Refresh the recipe's total expected can count."""
        total = sum(self.get_config().values())
        label = self.find("configure", "totalLabel", QLabel)
        if label:
            label.setText(f"Total Expected Cans: {total}")

    def save_config(self):
        """Validate the draft and persist a new recipe or replace the one being edited."""
        config = self.get_config()
        if sum(config.values()) == 0:
            QMessageBox.warning(
                self.pages["configure"],
                "Invalid Configuration",
                "Enable at least one can type with a positive quantity.",
            )
            return
        name_field = self.find("configure", "recipeNameInput", QLineEdit)
        name = name_field.text().strip() if name_field else ""
        if not name:
            name = self.editing_recipe
            index = 1
            while not name or name in self.recipes and name != self.editing_recipe:
                name = f"Custom Recipe {index}"
                index += 1
        if name in self.recipes and name != self.editing_recipe:
            QMessageBox.warning(
                self.pages["configure"], "Duplicate Recipe", "Please choose a unique recipe name."
            )
            return
        try:
            validate_recipe(config, self.registered_colors)
            recipes = dict(self.recipes)
            if self.editing_recipe is not None:
                recipes.pop(self.editing_recipe, None)
            recipes[name] = config.copy()
            save_recipes(self.recipe_file, recipes, self.registered_colors)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self.window, "Recipe Not Saved", str(error))
            return
        self.recipes = recipes
        self.editing_recipe = None
        self.config = config.copy()
        self.selected_recipe = name
        if name_field:
            name_field.clear()
        self.show("recipes")

    def rename_recipe(self):
        """Persist a custom recipe's new name without changing its quantities."""
        old_name = self.selected_recipe
        if old_name not in self.recipes:
            return
        name, accepted = QInputDialog.getText(
            self.window, "Rename Recipe", "Recipe name:", text=old_name
        )
        if not accepted:
            return
        name = name.strip()
        if name == old_name:
            return
        if not name or name in self.recipes:
            QMessageBox.warning(
                self.window, "Invalid Recipe Name", "Enter a nonempty, unique recipe name."
            )
            return
        recipes = {(name if key == old_name else key): value for key, value in self.recipes.items()}
        try:
            save_recipes(self.recipe_file, recipes, self.registered_colors)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self.window, "Recipe Not Saved", str(error))
            return
        self.recipes = recipes
        self.selected_recipe = name
        self.populate_recipes()

    def edit_recipe(self):
        """Load a selected saved recipe into a draft without changing it until Save."""
        if self.selected_recipe not in self.recipes:
            return
        self.editing_recipe = self.selected_recipe
        self.populate_color_controls(
            {name: value for name, value in self.recipes[self.selected_recipe].items() if value > 0}
        )
        self.find("configure", "recipeNameInput", QLineEdit).setText(self.selected_recipe)
        self.show("configure")

    def delete_recipe(self):
        """Delete the selected saved recipe after confirmation, preserving history."""
        name = self.selected_recipe
        if name not in self.recipes:
            return
        if (
            QMessageBox.question(
                self.window,
                "Delete Recipe",
                f'Delete recipe "{name}"? Past inspection history will remain.',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        recipes = {key: value for key, value in self.recipes.items() if key != name}
        try:
            save_recipes(self.recipe_file, recipes, self.registered_colors)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self.window, "Recipe Not Deleted", str(error))
            return
        self.recipes = recipes
        self.selected_recipe = next(iter(recipes), None)
        self.editing_recipe = None
        self.config = recipes.get(self.selected_recipe, {}).copy()
        self.populate_recipes()

    def populate_recipes(self):
        """Show recipe names only; details follow the current selection."""
        if not self.recipe_table:
            return
        if self.selected_recipe not in self.recipes:
            self.selected_recipe = next(iter(self.recipes), None)
        table = self.recipe_table
        table.blockSignals(True)
        table.setColumnCount(1)
        table.setHorizontalHeaderLabels(["Recipe"])
        table.setRowCount(len(self.recipes))
        for row, name in enumerate(self.recipes):
            table.setItem(row, 0, QTableWidgetItem(name))
            if name == self.selected_recipe:
                table.selectRow(row)
        table.blockSignals(False)
        self.update_recipe_labels()

    def select_recipe(self):
        """Use the selected table row as the active recipe."""
        row = self.recipe_table.currentRow()
        if row >= 0 and self.recipe_table.item(row, 0):
            self.selected_recipe = self.recipe_table.item(row, 0).text()
            self.update_recipe_labels()

    def update_recipe_labels(self):
        """Display the selected recipe name and its per-color quantities."""
        selected = self.selected_recipe in self.recipes
        self.rename_button.setEnabled(selected)
        self.edit_recipe_button.setEnabled(selected)
        self.delete_recipe_button.setEnabled(selected)
        config = self.recipes.get(self.selected_recipe, {})
        self.find("recipes", "runButton", QPushButton).setEnabled(
            selected and sum(config.values()) > 0
        )
        label = self.find("recipes", "selectedRecipeLabel", QLabel)
        if label:
            label.setText(f"Selected Recipe: {self.selected_recipe or 'None'}")
            label.setGeometry(20, 220, 610, 35)
        breakdown = self.find("recipes", "recipeBreakdownLabel", QLabel)
        if breakdown:
            breakdown.setGeometry(20, 255, 610, 85)
            breakdown.setWordWrap(True)
            breakdown.setText(
                "  |  ".join(f"{name}: {value}" for name, value in config.items() if value > 0)
                or (
                    "No colors in this recipe. Edit it before starting production."
                    if selected
                    else "Create a recipe to start production."
                )
            )

    def update_target(self):
        """Update the production screen's expected total."""
        label = self.find("run", "TargetQuantityLabel", QLabel)
        if label:
            label.setText(f"Target Quantity: {sum(self.config.values())}")

    def setup_camera_panel(self):
        """Keep original Qt Designer page, but show an actual large camera feed."""
        page = self.pages["run"]
        panel = self.find("run", "ProductionPanel", QFrame)
        panel.setGeometry(18, 95, 764, 386)
        panel.setStyleSheet("QFrame#ProductionPanel {background:#163759; border-radius:12px;}")
        geometry = {
            "varietyTitle": (18, 8, 450, 35),
            "TargetQuantityLabel": (485, 50, 255, 30),
            "currentCount": (485, 87, 255, 30),
            "countLabel1": (485, 130, 255, 36),
            "countLabel2": (485, 173, 255, 36),
            "countLabel3": (485, 216, 255, 36),
            "StatusLabel": (480, 260, 268, 46),
            "RunTimerLabel": (485, 318, 260, 24),
            "PackCountLabel": (485, 351, 260, 24),
        }
        for name, rect in geometry.items():
            label = self.find("run", name, QLabel)
            if label:
                label.setGeometry(*rect)
        for name in ("countLabel1", "countLabel2", "countLabel3"):
            self.find("run", name, QLabel).hide()
        self.count_table = QTableWidget(0, 3, panel)
        self.count_table.setGeometry(485, 127, 255, 128)
        self.count_table.setHorizontalHeaderLabels(["Color", "Count", "Target"])
        self.count_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.count_table.verticalHeader().hide()
        self.count_table.verticalHeader().setMinimumSectionSize(24)
        self.count_table.verticalHeader().setDefaultSectionSize(24)
        self.count_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.count_table.setStyleSheet(
            "QTableWidget {background:#F2F6FA;color:#172B42;} QHeaderView::section {background:#526D86;color:white;}"
        )
        self.count_table.show()
        self.preview = QLabel("CAMERA NOT STARTED", panel)
        self.preview.setObjectName("LiveCameraPreview")
        self.preview.setGeometry(16, 51, 451, 298)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet(
            "background:#071724; border:2px solid #487496; border-radius:8px; color:#cbd5e1; font-size:20px;"
        )
        self.preview.show()
        self.camera_note = QLabel("LIVE ELP USB  |  Yards trained vision pipeline", panel)
        self.camera_note.setGeometry(16, 352, 451, 24)
        self.camera_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.camera_note.setStyleSheet("color:#D4DFEC; font-size:12px; background:transparent;")
        self.camera_note.show()
        pause = self.find("run", "PauseButton", QPushButton)
        pause.setGeometry(25, 505, 190, 61)
        pause.setStyleSheet(
            "QPushButton {background:#F57C00; color:white; border-radius:12px; font-size:22px; font-weight:bold;}"
        )
        stop = self.find("run", "StopButton", QPushButton)
        stop.setGeometry(545, 505, 190, 61)
        stop.setStyleSheet(
            "QPushButton {background:#D32F2F; color:white; border-radius:12px; font-size:22px; font-weight:bold;}"
        )
        self.finish_button = QPushButton("FINISH BOX", page)
        self.finish_button.setGeometry(277, 505, 210, 61)
        self.finish_button.setStyleSheet(
            "QPushButton {background:#159447; color:white; border-radius:12px; font-size:22px; font-weight:bold;} QPushButton:hover {background:#20B455;}"
        )
        self.finish_button.clicked.connect(self.finish_box)
        self.finish_button.show()
        self.finish_button.setEnabled(False)
        self.undo_button = QPushButton("UNDO", panel)
        self.undo_button.setGeometry(485, 8, 80, 32)
        self.undo_button.clicked.connect(self.undo)
        self.verify_button = QPushButton("REVIEW", panel)
        self.verify_button.setGeometry(575, 8, 80, 32)
        self.verify_button.clicked.connect(self.verify_box)
        self.silence_button = QPushButton("SILENCE", panel)
        self.silence_button.setGeometry(665, 8, 85, 32)
        self.silence_button.clicked.connect(
            lambda: self.queue_command(self.camera.silence_alarm) if self.camera else None
        )
        for button in (self.undo_button, self.verify_button, self.silence_button):
            button.setStyleSheet(
                "QPushButton {background:#526D86;color:white;border-radius:6px;font-size:14px;font-weight:bold;}"
            )
            button.setEnabled(False)
            button.show()
        self.refresh_counts()

    def refresh_counts(self):
        """Refresh displayed counts from the worker's most recent snapshot."""
        self.count_table.setRowCount(len(self.config))
        for row, (name, target) in enumerate(self.config.items()):
            for column, value in enumerate((name, self.counts.get(name, 0), target)):
                self.count_table.setItem(row, column, QTableWidgetItem(str(value)))
        total = sum(self.counts.values())
        label = self.find("run", "currentCount", QLabel)
        if label:
            label.setText(f"Detected: {total} / {sum(self.config.values())}")
        label = self.find("run", "PackCountLabel", QLabel)
        if label:
            label.setText(f"Boxes Passed: {self.completed_packs}")

    def start_run(self):
        """Open a preview first; count only after the operator clears the ROI."""
        if self.selected_recipe not in self.recipes or not any(
            self.recipes[self.selected_recipe].values()
        ):
            QMessageBox.warning(
                self.window,
                "Recipe Required",
                "Create or edit a recipe with at least one can before starting production.",
            )
            self.show("recipes")
            return
        if not self.stop_camera():
            return
        self.config = self.recipes.get(self.selected_recipe, {}).copy()
        self.counts = dict.fromkeys(getattr(self, "config", {"Red": 0, "Green": 0, "Blue": 0}), 0)
        self.model_ready = self.box_started = self.running = False
        self._finishing = self._command_pending = False
        self.last_metadata = {}
        self.elapsed = 0
        self.timer.stop()
        self.show("run")
        self.refresh_counts()
        self.finish_button.setText("START BOX")
        self.finish_button.setEnabled(False)
        self.undo_button.setEnabled(False)
        self.verify_button.setEnabled(False)
        self.find("run", "PauseButton", QPushButton).setEnabled(False)
        self.set_run_status("LOADING MODEL")
        self.preview.setText("OPENING CAMERA...")
        self.camera_note.setText("Opening the station camera and model...")
        self.camera = CameraWorker(
            self.camera_settings,
            source=self.camera_source,
            vision_root=self.vision_root,
            backend=self.backend,
            model=self.model,
            recipe=self.config,
            vision_options=self.vision_options,
        )
        self.camera.frame_ready.connect(self.on_camera_frame)
        self.camera.camera_error.connect(self.on_camera_error)
        self.camera.command_done.connect(self.on_worker_command)
        self.camera.start()

    @Slot(object, object, object, object)
    def on_camera_frame(self, frame, events, counts, metadata):
        """Consume one preview; all model frames are processed in the worker."""
        worker = self.sender()
        if worker is not None:
            worker.preview_consumed()
        if worker is not None and worker is not self.camera:
            return
        if self.current != "run":
            return
        rgb = frame[:, :, ::-1].copy()
        height, width = rgb.shape[:2]
        image = QImage(rgb.data, width, height, rgb.strides[0], QImage.Format.Format_RGB888).copy()
        self.preview.setPixmap(
            QPixmap.fromImage(image).scaled(
                self.preview.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        if self._finishing:
            return
        self.apply_snapshot(counts, metadata)
        self.update_run_state()

    def apply_snapshot(self, counts, metadata):
        """Keep the labels tied to the shared counter's snapshot."""
        self.counts = dict(counts)
        self.last_metadata = dict(metadata)
        self.model_ready = bool(metadata.get("ready"))
        self.pipeline_recipe = metadata.get("recipe")
        self.refresh_counts()

    def update_run_state(self):
        """Show the same ready/review state that controls the stack light."""
        metadata = self.last_metadata
        recipe_matches = metadata.get("recipe") == self.config
        usable = self.model_ready and recipe_matches and not self._command_pending
        self.finish_button.setEnabled(usable)
        self.silence_button.setEnabled(usable and bool(metadata.get("buzzer_active")))
        self.undo_button.setEnabled(usable and self.box_started)
        self.verify_button.setEnabled(usable and self.box_started and bool(metadata.get("reviews")))
        pause = self.find("run", "PauseButton", QPushButton)
        pause.setEnabled(usable and self.box_started)
        if not self.model_ready:
            self.set_run_status("MODEL NOT READY")
        elif not recipe_matches:
            self.set_run_status("RECIPE MISMATCH")
        elif metadata.get("final_result"):
            self.set_run_status(metadata["final_result"])
            self.camera_note.setText("Result saved. Clear the count area, then START NEXT BOX.")
        elif not self.box_started:
            self.set_run_status("READY TO START")
            self.camera_note.setText("Clear the yellow count area, then press START BOX.")
        elif not self.running:
            self.set_run_status("PAUSED", "RESUME")
            self.camera_note.setText("Counting paused. Keep cans still until RESUME.")
        else:
            status = metadata.get("status", "IN PROGRESS")
            if metadata.get("framing_warning"):
                status = "FRAMING WARNING"
            self.set_run_status(status, "PAUSE")
            fps = metadata.get("processed_fps", 0.0)
            self.camera_note.setText(
                f"{str(metadata.get('backend', '?')).upper()} | {fps:.1f} analyzed FPS | Yellow: count | Pink: defect"
            )

    @Slot(str)
    def on_camera_error(self, message):
        """Stop accepting boxes when camera, model or GPIO startup fails."""
        if self.sender() is not None and self.sender() is not self.camera:
            return
        self.timer.stop()
        self.running = self.model_ready = False
        self._finishing = self._command_pending = False
        self.finish_button.setEnabled(False)
        self.undo_button.setEnabled(False)
        self.verify_button.setEnabled(False)
        self.find("run", "PauseButton", QPushButton).setEnabled(False)
        self.silence_button.setEnabled(False)
        self.set_run_status("STATION ERROR")
        self.preview.setText("STATION ERROR")
        self.camera_note.setText(message[:90])
        QMessageBox.warning(
            self.window,
            "Station Could Not Run",
            message + "\n\nClose other camera/counting programs, check the connections, "
            "then restart Production Run.",
        )

    def tick(self):
        """Advance the displayed timer only while counting is active."""
        self.elapsed += 1
        hours, remainder = divmod(self.elapsed, 3600)
        minutes, seconds = divmod(remainder, 60)
        self.find("run", "RunTimerLabel", QLabel).setText(
            f"Run Time: {hours:02}:{minutes:02}:{seconds:02}"
        )

    def set_run_status(self, text, button_text="PAUSE"):
        """Green requires a ready recipe; setup, pauses and pending checks are yellow."""
        status = self.find("run", "StatusLabel", QLabel)
        status.setText(text)
        green = text == "PASS" or (
            text == "RECIPE REACHED" and self.last_metadata.get("pack_ready")
        )
        red = any(
            term in text
            for term in ("FAIL", "REVIEW", "OVER TARGET", "ERROR", "MISMATCH", "NOT READY")
        )
        background = "#159447" if green else "#D32F2F" if red else "#B45309"
        status.setStyleSheet(
            f"background:{background};color:white;font-size:14px;"
            "font-weight:bold;border-radius:8px;"
        )
        self.find("run", "PauseButton", QPushButton).setText(button_text)

    def queue_command(self, action):
        """Disable duplicate clicks until the worker acknowledges the command."""
        if not self.camera or not self.camera.isRunning() or self._command_pending:
            return False
        self._command_pending = True
        self.update_run_state()
        action()
        return True

    def pause_run(self):
        """Pause/resume on the processing thread, retaining the current box."""
        if self.box_started:
            self.queue_command(lambda: self.camera.set_active(not self.running))

    def undo(self):
        """Undo the last count action using the terminal program's ledger."""
        if self.box_started:
            self.queue_command(self.camera.undo)

    def verify_box(self):
        """Acknowledge a review only after checking the actual carton."""
        answer = QMessageBox.question(
            self.window,
            "Review Box",
            "Have you checked the physical carton? This clears review flags; it does not change counts.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.queue_command(self.camera.acknowledge_review)

    def finish_box(self):
        """Freeze the worker before reading and saving its final counts."""
        if not self.model_ready or self.pipeline_recipe != self.config:
            return
        if not self.box_started:
            self.queue_command(self.camera.start_box)
        elif self.queue_command(self.camera.freeze_box):
            self._finishing = True
            self.set_run_status("FINISHING BOX")

    @Slot(str, object)
    def on_worker_command(self, command, result):
        """Use the worker's final snapshot, never a cached preview count."""
        if self.sender() is not None and self.sender() is not self.camera:
            return
        self._command_pending = False
        self.apply_snapshot(result["counts"], result["metadata"])
        self.running = result["active"]
        if command == "start":
            self.box_started = True
            self.elapsed = 0
            self.find("run", "RunTimerLabel", QLabel).setText("Run Time: 00:00:00")
            self.finish_button.setText("FINISH BOX")
        if self.running:
            self.timer.start(1000)
        else:
            self.timer.stop()
        if command == "finish":
            self.save_finished_box()
        self.update_run_state()

    def save_finished_box(self):
        """Save a frozen carton and wait for an explicit Start Next Box action."""
        try:
            if not sum(self.counts.values()):
                answer = QMessageBox.question(
                    self.window,
                    "No Cans Counted",
                    "No cans were counted. Save this box as FAIL?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            status = inspection_status(self.config, self.counts, self.last_metadata)
            record = save_box(
                self.history_file,
                self.selected_recipe,
                self.config,
                self.counts,
                mode="PI-VISION-ROI",
                status_override=status,
            )
            self.camera.finish_result(record["Status"])
            self.completed_packs += int(record["Status"] == "PASS")
            self.box_started = False
            self.finish_button.setText("START NEXT BOX")
            self.refresh_counts()
            QMessageBox.information(
                self.window,
                "Box Saved",
                f"Status: {status}\n"
                + "  |  ".join(f"{name}: {value}" for name, value in self.counts.items())
                + "\n\nPosition the next carton and clear the count area. "
                "Press START NEXT BOX when ready.",
            )
        except OSError as error:
            QMessageBox.warning(
                self.window,
                "Box Not Saved",
                str(error)
                + "\nThe box is paused. Retry FINISH BOX after fixing the save location.",
            )
        finally:
            self._finishing = False

    def confirm_discard_box(self):
        """Ask before leaving an unsaved box with counted cans."""
        if not self.box_started or not sum(self.counts.values()):
            return True
        answer = QMessageBox.question(
            self.window,
            "Discard Current Box?",
            "This box has not been saved. Leave and discard its counts?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def stop_camera(self):
        """Wait for worker cleanup; retain its reference if hardware is still busy."""
        if self.camera is not None:
            if not self.camera.stop():
                QMessageBox.warning(
                    self.window,
                    "Station Is Still Closing",
                    "The camera/model has not finished closing. Wait a moment and try again.",
                )
                return False
            self.camera = None
        return True

    def stop_run(self):
        """Release camera, Hailo and GPIO before returning to the home screen."""
        if not self.confirm_discard_box() or not self.stop_camera():
            return
        self.timer.stop()
        self.running = False
        self.show("home")

    def wrong_can(self):
        """Explain the current count policy when the inspection help is opened."""
        QMessageBox.information(
            self.window,
            "Counting",
            "Confirmed cans in the yellow area are counted as packed. "
            "The left defect line subtracts removed cans. Check the actual carton if a review is shown.",
        )

    def shutdown(self):
        """Close the hardware before Qt destroys the application."""
        if self.current == "run" and not self.confirm_discard_box():
            return False
        if not self.stop_camera():
            return False
        self.timer.stop()
        return True


def parse_arguments(argv=None):
    """Use the same station/config/GPIO options as the terminal Pi runner."""
    parser = argparse.ArgumentParser(description="Yards Pi touchscreen and shared vision counter")
    parser.add_argument("--source", "--camera", type=int, default=None, help="USB camera index")
    parser.add_argument("--vision-root", type=Path, default=VISION_ROOT)
    parser.add_argument("--backend", choices=["hailo", "onnx", "auto"], default="hailo")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--config-dir", type=Path)
    parser.add_argument("--runtime-config", type=Path)
    parser.add_argument("--color-config", type=Path)
    parser.add_argument("--calibration-config", type=Path)
    parser.add_argument("--view-config", type=Path)
    parser.add_argument("--buzzer-seconds", type=float, default=None)
    parser.add_argument("--gpio", action="store_true")
    parser.add_argument("--gpio-active-low", action="store_true")
    parser.add_argument("--gpio-chip", type=int)
    parser.add_argument("--camera-format", choices=["MJPG", "YUYV"])
    parser.add_argument("--camera-width", type=int)
    parser.add_argument("--camera-height", type=int)
    parser.add_argument("--camera-fps", type=float)
    parser.add_argument("--preview-fps", type=float)
    parser.add_argument("--output", type=Path, help="Private observations/timing folder")
    parser.add_argument(
        "--windowed", action="store_true", help="Open a resizable window instead of fullscreen"
    )
    args = parser.parse_args(argv)
    if args.buzzer_seconds is not None and not 0 < args.buzzer_seconds <= 30:
        parser.error("--buzzer-seconds must be more than zero and at most 30")
    if (args.gpio_active_low or args.gpio_chip is not None) and not args.gpio:
        parser.error("--gpio-active-low and --gpio-chip require --gpio")
    for name in ("camera_width", "camera_height", "camera_fps"):
        if getattr(args, name) is not None and getattr(args, name) <= 0:
            parser.error("--" + name.replace("_", "-") + " must be positive")
    if args.preview_fps is not None and args.preview_fps < 0:
        parser.error("--preview-fps must be zero or positive")
    return args


def main(argv=None):
    """Launch on the Pi desktop using its existing Hailo Python environment."""
    args = parse_arguments(argv)
    app = QApplication(sys.argv[:1])
    options = dict(
        config_dir=args.config_dir,
        runtime=args.runtime_config,
        colors=args.color_config,
        calibration_config=args.calibration_config,
        view=args.view_config,
        buzzer_seconds=args.buzzer_seconds,
        gpio=args.gpio,
        gpio_active_low=args.gpio_active_low,
        gpio_chip=args.gpio_chip,
        output=args.output,
    )
    camera = {
        key: value
        for key, value in dict(
            camera_format=args.camera_format,
            frame_width=args.camera_width,
            frame_height=args.camera_height,
            camera_fps=args.camera_fps,
            preview_fps=args.preview_fps,
        ).items()
        if value is not None
    }
    try:
        hmi = HMI(
            camera_source=args.source,
            vision_root=args.vision_root,
            backend=args.backend,
            model=args.model,
            vision_options=options,
            camera_settings=camera,
            windowed=args.windowed,
        )
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
        QMessageBox.critical(None, "Station Setup", str(error))
        return 1
    # Holding hmi here keeps its QObject and windows alive for the event loop.
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
