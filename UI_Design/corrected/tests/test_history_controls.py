"""Exercise history buttons and dialogs through the embedded touchscreen page."""

import csv
from pathlib import Path
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from test_integration import app, station
from main import HMI
from history_store import save_box


@pytest.fixture
def history_hmi(app, station, tmp_path):
    """Open the real scaled history page with one saved inspection."""
    hmi = HMI(windowed=True, vision_root=station, data_dir=tmp_path)
    save_box(hmi.history_file, "Test", {"Red": 1}, {"Red": 1})
    hmi.show("history")
    hmi.window.show()
    app.processEvents()
    yield hmi
    hmi.window.close()


def click_page_button(hmi, button):
    """Send a mouse click through the graphics view instead of calling a handler."""
    view = hmi.history_view
    point = button.mapTo(hmi.history, button.rect().center())
    viewport_point = view.mapFromScene(view.proxy.mapToScene(point))
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=viewport_point)


@pytest.mark.parametrize("action", ["details", "clear", "export"])
def test_history_dialogs_use_main_window(history_hmi, monkeypatch, tmp_path, action):
    """Real modal messages must appear outside the graphics proxy and accept clicks."""
    hmi = history_hmi
    hmi.history.table.selectRow(0)
    target = tmp_path / "report.csv"
    parents = []

    def choose_file(parent, *args):
        parents.append(parent)
        return str(target), "CSV"

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose_file)
    seen = []

    def respond():
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QMessageBox):
            seen.append((dialog.parentWidget(), dialog.graphicsProxyWidget(), dialog.text()))
            choice = QMessageBox.Yes if action == "clear" else QMessageBox.Ok
            dialog.button(choice).click()
        else:
            # Close any unexpected message rather than hanging the test.
            for widget in QApplication.topLevelWidgets():
                for message in widget.findChildren(QMessageBox):
                    message.reject()

    QTimer.singleShot(100, respond)
    button = getattr(hmi.history, action + "_button")
    click_page_button(hmi, button)
    assert seen and seen[0][0] is hmi.window and seen[0][1] is None
    if action == "clear":
        assert not hmi.history_file.exists()
        assert hmi.history.table.rowCount() == 0
        assert hmi.history.total_label.text().endswith("\n0")
    elif action == "export":
        assert parents == [hmi.window]
        with target.open(encoding="utf-8-sig", newline="") as stream:
            assert list(csv.DictReader(stream))[0]["Recipe"] == "Test"
    else:
        assert "Expected: Red: 1" in seen[0][2]


def test_history_errors_preserve_data(history_hmi, monkeypatch, tmp_path):
    """Handle malformed details, overwrite attempts and failed disk operations."""
    hmi = history_hmi
    history = hmi.history
    info = Mock()
    warning = Mock()
    monkeypatch.setattr(QMessageBox, "information", info)
    monkeypatch.setattr(QMessageBox, "warning", warning)
    history.table.selectRow(0)
    for payload in ("broken", "[]", "null"):
        history._records[0]["Expected JSON"] = payload
        history.details_button.click()
        assert "unreadable" in info.call_args.args[2]
    before = hmi.history_file.read_bytes()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(hmi.history_file), "CSV"))
    history.export_button.click()
    assert hmi.history_file.read_bytes() == before
    assert "different filename" in warning.call_args.args[2]
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.No)
    history.clear_button.click()
    assert hmi.history_file.read_bytes() == before
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "unlink", Mock(side_effect=PermissionError("read only")))
        history.clear_button.click()
    assert history.table.rowCount() == 1
    assert hmi.history_file.read_bytes() == before
    target = tmp_path / "report.csv"
    target.write_text("previous report")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(target), "CSV"))
    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "replace", Mock(side_effect=PermissionError("read only")))
        history.export_button.click()
    assert target.read_text() == "previous report"
    assert not list(tmp_path.glob(".inspection-export-*.tmp"))


def test_empty_history_and_export_cancel(history_hmi, monkeypatch, tmp_path):
    """Cancel exports without writing files and explain empty history actions."""
    history = history_hmi.history
    info = Mock()
    monkeypatch.setattr(QMessageBox, "information", info)
    chooser = Mock(return_value=("", ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", chooser)
    history.export_button.click()
    assert not info.called
    history.table.setCurrentCell(-1, -1)
    history.details_button.click()
    assert "select an inspection" in info.call_args.args[2]
    history._records = []
    history.export_button.click()
    assert "no inspection records" in info.call_args.args[2]
    assert chooser.call_count == 1


def test_export_file_dialog_is_usable(history_hmi, monkeypatch, tmp_path):
    """Select a destination through the actual Qt file dialog, then dismiss success."""
    hmi = history_hmi
    target = tmp_path / "chosen-report.csv"
    original = QFileDialog.getSaveFileName
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args: original(*args, options=QFileDialog.Option.DontUseNativeDialog),
    )
    observed = []
    timer = QTimer()
    ticks = []

    def respond():
        ticks.append(1)
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QFileDialog):
            observed.append(dialog.parentWidget())
            dialog.selectFile(str(target))
            dialog.accept()
        elif isinstance(dialog, QMessageBox):
            observed.append(dialog.text())
            dialog.accept()
        if len(ticks) > 100:
            if dialog is not None:
                dialog.reject()
            timer.stop()

    timer.timeout.connect(respond)
    timer.start(25)
    try:
        click_page_button(hmi, hmi.history.export_button)
    finally:
        timer.stop()
    assert observed[0] is hmi.window
    assert target.exists()
    assert str(target.resolve()) in observed[-1]


def test_export_adds_extension_and_keeps_extra_columns(history_hmi, monkeypatch, tmp_path):
    """Export a CSV that keeps additional saved fields and Unicode recipe names."""
    history = history_hmi.history
    history._records[0]["Operator note"] = "Checked"
    history._records[0]["Recipe"] = "Variety \u2013 special"
    monkeypatch.setattr(QMessageBox, "information", Mock())
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "report"), "CSV")
    )
    history.export_button.click()
    with (tmp_path / "report.csv").open(encoding="utf-8-sig", newline="") as stream:
        record = list(csv.DictReader(stream))[0]
    assert record["Recipe"] == "Variety \u2013 special"
    assert record["Operator note"] == "Checked"
