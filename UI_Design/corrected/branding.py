"""Load the same Yards logo for Designer pages and the history screen.

CS488 Capstone, Team 1.
"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QListView

LOGO = Path(__file__).resolve().with_name("yards_logo.png")


def logo_label(parent, width=150, height=51):
    """Reuse an existing Designer label or create one, preserving image proportions."""
    label = parent.findChild(QLabel, "yardsLogoLabel")
    if label is None:
        label = QLabel(parent)
        label.setObjectName("yardsLogoLabel")
    pixmap = QPixmap(str(LOGO))
    if pixmap.isNull():
        raise RuntimeError("Cannot load Yards logo: " + str(LOGO))
    label.setFixedSize(width, height)
    label.setScaledContents(False)
    label.setPixmap(
        pixmap.scaled(
            width,
            height,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    )
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setStyleSheet("background:transparent;border:none;")
    label.setAccessibleName("Yards Brewing Company logo")
    label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    return label


def style_color_combo(combo):
    """Keep color selectors readable with either a light or dark desktop theme."""
    combo.setView(QListView(combo))
    combo.setStyleSheet(
        "QComboBox {background:#FFFFFF;color:#172B42;min-height:34px;"
        "font-size:16px;padding-left:8px;border:1px solid #8CA3B8;}"
        "QComboBox:disabled {background:#DCE6F0;color:#526D86;}"
    )
    combo.view().setStyleSheet(
        "QListView {background:#FFFFFF;color:#172B42;"
        "selection-background-color:#1765A8;selection-color:#FFFFFF;"
        "border:1px solid #8CA3B8;font-size:16px;outline:0;}"
        "QListView::item {background:#FFFFFF;color:#172B42;min-height:36px;padding:4px 10px;}"
        "QListView::item:selected {background:#1765A8;color:#FFFFFF;}"
        "QListView::item:hover {background:#DCE6F0;color:#172B42;}"
        "QListView::item:selected:hover {background:#1765A8;color:#FFFFFF;}"
    )
