"""Keep recipe membership separate from persistent calibrated system colors."""

import json
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox, QLineEdit, QComboBox
from test_integration import app, station
from test_color_workflow import orange_profile
from main import HMI
from profile_store import use_profile, load_profile, delete_color
from recipe_store import load_recipes, save_recipes, compatible_recipe


@pytest.fixture
def color_hmi(app, station, orange_profile, tmp_path, monkeypatch):
    """Use a local four-color station without opening hardware."""
    use_profile(tmp_path / "station_state.json", orange_profile)
    monkeypatch.setattr(QMessageBox, "information", Mock())
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    hmi = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    yield hmi
    hmi.window.close()


def choose(monkeypatch, color, confirm=True):
    """Choose a system color using the real dialog's selector."""

    def select(dialog):
        combo = dialog.findChild(QComboBox)
        combo.setCurrentText(color)
        return QDialog.Accepted

    monkeypatch.setattr(QInputDialog, "exec", select)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a: QMessageBox.Yes if confirm else QMessageBox.No
    )


def test_draft_add_remove_save_and_restart(color_hmi, station, tmp_path):
    """Removing a color excludes it from targets but retains detection and calibration."""
    hmi = color_hmi
    original_profile = hmi.color_path.read_bytes()
    hmi.new_recipe()
    assert hmi.color_table.rowCount() == 0
    assert hmi.existing_colors.count() == 5
    hmi.add_existing_color(hmi.existing_colors.findData("orange"))
    hmi.quantity_inputs["Orange"].setValue(3)
    hmi.add_existing_color(hmi.existing_colors.findData("red"))
    assert hmi.quantity_inputs["Orange"].value() == 3
    assert hmi.existing_colors.findData("orange") == -1
    hmi.color_table.cellWidget(0, 2).click()
    assert "Orange" not in hmi.quantity_inputs
    assert hmi.existing_colors.findData("orange") > 0
    assert "orange" in hmi.registered_colors
    assert hmi.get_config()["Orange"] == 0
    assert hmi.color_path.read_bytes() == original_profile
    hmi.find("configure", "recipeNameInput", QLineEdit).setText("Only red")
    hmi.save_config()
    assert hmi.recipes["Only red"]["Red"] == 1
    assert hmi.recipes["Only red"]["Orange"] == 0
    restarted = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    try:
        assert "orange" in restarted.registered_colors
        assert restarted.recipes["Only red"]["Orange"] == 0
    finally:
        restarted.window.close()


def test_delete_unused_color_persists_and_preserves_history(
    color_hmi, station, tmp_path, monkeypatch
):
    """Deleting an unused color updates the selected profile across app restarts."""
    hmi = color_hmi
    old_path = hmi.color_path
    old_data = old_path.read_bytes()
    hmi.history_file.write_text("historical records")
    hmi.recipes["Saved RGB"] = dict(hmi.config)
    save_recipes(hmi.recipe_file, hmi.recipes, hmi.registered_colors)
    hmi.new_recipe()
    hmi.add_existing_color(hmi.existing_colors.findData("orange"))
    choose(monkeypatch, "Orange")
    hmi.delete_system_color()
    assert "orange" not in hmi.registered_colors
    assert "Orange" not in hmi.quantity_inputs
    assert hmi.existing_colors.findData("orange") == -1
    assert old_path.read_bytes() == old_data
    assert hmi.history_file.read_text() == "historical records"
    assert load_profile(hmi.profile_state) == hmi.color_path.resolve()
    restarted = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    try:
        assert "orange" not in restarted.registered_colors
        assert "Saved RGB" in restarted.recipes
        assert "Orange" not in restarted.recipes["Saved RGB"]
    finally:
        restarted.window.close()


def test_delete_cancel_in_use_and_disk_failure(color_hmi, monkeypatch):
    """No cancellation, dependency rejection or failed save can alter active settings."""
    hmi = color_hmi
    state = hmi.profile_state.read_bytes()
    old_path = hmi.color_path
    choose(monkeypatch, "Orange", confirm=False)
    hmi.delete_system_color()
    assert hmi.profile_state.read_bytes() == state
    choose(monkeypatch, "Red")
    hmi.delete_system_color()
    assert "Station Recipe" in str(QMessageBox.warning.call_args)
    assert hmi.color_path == old_path
    choose(monkeypatch, "Orange")
    monkeypatch.setattr("profile_store.use_profile", Mock(side_effect=OSError("disk full")))
    hmi.delete_system_color()
    assert "disk full" in str(QMessageBox.warning.call_args)
    assert hmi.color_path == old_path and "orange" in hmi.registered_colors
    assert hmi.profile_state.read_bytes() == state
    assert not list((hmi.profile_state.parent / "color-profiles").glob("*.json"))


def test_deletion_rejects_last_color_and_required_recipe(station, tmp_path):
    """Never remove the final color or leave a positive saved target unregistered."""
    data = json.loads((station / "configs/colors.json").read_text())
    data["colors"] = {"red": data["colors"]["red"]}
    profile = tmp_path / "red.json"
    profile.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="at least one"):
        delete_color(profile, tmp_path / "state.json", "red", {})
    with pytest.raises(ValueError, match="still required"):
        delete_color(
            station / "configs/colors.json", tmp_path / "state.json", "red", {"Test": {"Red": 1}}
        )
    assert compatible_recipe({"Red": 1, "Orange": 0}, ("red",)) == {"Red": 1}
    with pytest.raises(ValueError):
        compatible_recipe({"Red": 1, "Orange": 2}, ("red",))


def test_calibration_preserves_draft_membership(color_hmi, monkeypatch):
    """Recalibrating keeps selected draft colors and their unsaved quantities."""
    hmi = color_hmi
    hmi.new_recipe()
    hmi.add_existing_color(hmi.existing_colors.findData("orange"))
    hmi.quantity_inputs["Orange"].setValue(7)
    dialog = Mock(saved_profile=str(hmi.color_path))
    monkeypatch.setattr("color_setup.ColorSetupDialog", lambda *a: dialog)
    hmi.configure_colors()
    assert set(hmi.quantity_inputs) == {"Orange"}
    assert hmi.quantity_inputs["Orange"].value() == 7
