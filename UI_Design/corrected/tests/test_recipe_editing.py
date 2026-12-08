"""Persist recipe edits/deletions and confirmed color removal across restarts."""

import json
from unittest.mock import Mock
from PySide6.QtWidgets import QLineEdit, QMessageBox, QPushButton, QLabel
from test_integration import app, station
from test_color_management import color_hmi, choose
from test_color_workflow import orange_profile
from main import HMI
from recipe_store import save_recipes, load_recipes
from profile_store import use_profile, recipe_path


def test_edit_cancel_save_restart_and_name_only_list(color_hmi, station, tmp_path):
    """Editing a recipe changes the saved row only after Save, even for Station Recipe."""
    hmi = color_hmi
    hmi.show("recipes")
    assert hmi.rename_button.isVisible()
    assert hmi.edit_recipe_button.isVisible()
    assert hmi.delete_recipe_button.isVisible()
    original = dict(hmi.recipes["Station Recipe"])
    hmi.edit_recipe_button.click()
    hmi.quantity_inputs["Red"].setValue(2)
    hmi.find("configure", "cancelButton", QPushButton).click()
    assert hmi.recipes["Station Recipe"] == original
    hmi.edit_recipe_button.click()
    hmi.quantity_inputs["Red"].setValue(2)
    hmi.remove_recipe_color("Green")
    hmi.find("configure", "recipeNameInput", QLineEdit).setText("Revised")
    hmi.save_config()
    assert "Station Recipe" not in hmi.recipes
    assert hmi.selected_recipe == "Revised"
    assert hmi.recipes["Revised"]["Red"] == 2
    assert hmi.recipes["Revised"]["Green"] == 0
    assert hmi.recipe_table.columnCount() == 1
    assert "Red: 2" in hmi.find("recipes", "recipeBreakdownLabel", QLabel).text()
    restarted = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    try:
        assert restarted.recipes == hmi.recipes
    finally:
        restarted.window.close()


def test_delete_last_recipe_restart_and_create(color_hmi, station, tmp_path, monkeypatch):
    """An empty catalog persists without resurrecting Station Recipe or opening hardware."""
    hmi = color_hmi
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.No)
    hmi.delete_recipe_button.click()
    assert "Station Recipe" in hmi.recipes
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    hmi.delete_recipe_button.click()
    assert hmi.recipes == {} and hmi.selected_recipe is None
    assert not hmi.find("recipes", "runButton", QPushButton).isEnabled()
    hmi.start_run()
    assert hmi.camera is None
    restarted = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    try:
        assert restarted.recipes == {}
        restarted.new_recipe()
        restarted.add_existing_color(restarted.existing_colors.findData("red"))
        restarted.save_config()
        assert len(restarted.recipes) == 1
    finally:
        restarted.window.close()


def test_color_delete_lists_recipes_removes_targets_and_keeps_empty_recipe(
    color_hmi, station, tmp_path, monkeypatch
):
    """Confirmed deletion updates all recipes and persists a consistent color/catalog pair."""
    hmi = color_hmi
    hmi.recipes["Red only"] = dict(Red=3, Green=0, Blue=0, Orange=0)
    save_recipes(hmi.recipe_file, hmi.recipes, hmi.registered_colors)
    old_recipes = hmi.recipe_file.read_bytes()
    old_path = hmi.recipe_file
    hmi.selected_recipe = "Red only"
    choose(monkeypatch, "Red")
    confirm = Mock(return_value=QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, "question", confirm)
    hmi.delete_system_color()
    assert "Station Recipe" in confirm.call_args.args[2]
    assert "Red only" in confirm.call_args.args[2]
    assert "red" not in hmi.registered_colors
    assert "Red" not in hmi.recipes["Station Recipe"]
    assert hmi.recipes["Station Recipe"]["Green"] == 4
    assert sum(hmi.recipes["Red only"].values()) == 0
    assert not hmi.find("recipes", "runButton", QPushButton).isEnabled()
    assert old_path.read_bytes() == old_recipes
    # A later calibration selection must retain the current recipe snapshot.
    use_profile(hmi.profile_state, hmi.color_path)
    assert recipe_path(hmi.profile_state, old_path) == hmi.recipe_file
    restarted = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    try:
        assert restarted.recipes == hmi.recipes
        assert "red" not in restarted.registered_colors
        restarted.selected_recipe = "Red only"
        restarted.edit_recipe()
        restarted.add_existing_color(restarted.existing_colors.findData("green"))
        restarted.save_config()
        assert restarted.recipes["Red only"]["Green"] == 1
    finally:
        restarted.window.close()


def test_recipe_and_color_save_failures_leave_active_files(color_hmi, monkeypatch):
    """Failed writes preserve both current memory and selected on-disk snapshots."""
    hmi = color_hmi
    initial = dict(hmi.recipes)
    hmi.edit_recipe()
    hmi.quantity_inputs["Red"].setValue(8)
    with monkeypatch.context() as scoped:
        scoped.setattr("main.save_recipes", Mock(side_effect=OSError("disk full")))
        hmi.save_config()
        assert hmi.recipes == initial
        scoped.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
        hmi.delete_recipe()
        assert hmi.recipes == initial
    choose(monkeypatch, "Red")
    state = hmi.profile_state.read_bytes()
    with monkeypatch.context() as scoped:
        scoped.setattr("profile_store.save_recipes", Mock(side_effect=OSError("disk full")))
        hmi.delete_system_color()
    assert hmi.profile_state.read_bytes() == state
    assert hmi.recipes == initial and "red" in hmi.registered_colors


def test_legacy_recipes_migrate_without_losing_custom_names(tmp_path):
    """Old mappings still use runtime defaults until saved as an editable catalog."""
    path = tmp_path / "recipes.json"
    path.write_text(json.dumps({"Station Recipe": {"Red": 9}, "Old custom": {"Green": 2}}))
    recipes = load_recipes(path, {"Red": 1})
    assert recipes["Station Recipe"]["Red"] == 1
    assert recipes["Old custom"]["Green"] == 2
    save_recipes(path, recipes)
    assert load_recipes(path, {"Red": 7}) == recipes
