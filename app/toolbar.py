from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import QColorDialog, QComboBox, QSpinBox, QToolBar, QToolButton

from app.objects import PDF_FONT_FAMILIES, TextOverlay, TextStyle


class EditorToolBar(QToolBar):
    openRequested = Signal()
    exportRequested = Signal()
    addTextRequested = Signal()
    addImageRequested = Signal()
    pasteImageRequested = Signal()
    deleteRequested = Signal()
    zoomChanged = Signal(float)
    styleChanged = Signal(object)
    freeResizeToggled = Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__("Editor", parent)
        self._style_guard = False
        self._color = QColor("#111111")
        self.setMovable(False)
        self._build_actions()
        self._build_style_controls()

    def set_selected_text(self, overlay: TextOverlay | None) -> None:
        if overlay is None:
            return
        self._style_guard = True
        self._family_combo.setCurrentText(overlay.font_family)
        self._size_spin.setValue(int(round(overlay.font_size)))
        self._bold_action.setChecked(overlay.bold)
        self._italic_action.setChecked(overlay.italic)
        self._alignment_combo.setCurrentText(overlay.alignment.title())
        self._color = QColor(overlay.color)
        self._update_color_button()
        self._style_guard = False

    def set_zoom(self, zoom: float) -> None:
        self._zoom_spin.blockSignals(True)
        self._zoom_spin.setValue(int(round(zoom * 100)))
        self._zoom_spin.blockSignals(False)

    def current_style(self) -> TextStyle:
        return TextStyle(
            font_family=self._family_combo.currentText(),
            font_size=float(self._size_spin.value()),
            color=self._color.name(),
            bold=self._bold_action.isChecked(),
            italic=self._italic_action.isChecked(),
            alignment=self._alignment_combo.currentText().lower(),
        )

    def _build_actions(self) -> None:
        open_action = QAction("Open", self)
        open_action.triggered.connect(self.openRequested.emit)
        self.addAction(open_action)

        export_action = QAction("Export", self)
        export_action.triggered.connect(self.exportRequested.emit)
        self.addAction(export_action)

        self.addSeparator()

        add_text_action = QAction("Add Text", self)
        add_text_action.triggered.connect(self.addTextRequested.emit)
        self.addAction(add_text_action)

        add_image_action = QAction("Add Image", self)
        add_image_action.triggered.connect(self.addImageRequested.emit)
        self.addAction(add_image_action)

        paste_image_action = QAction("Paste Image", self)
        paste_image_action.triggered.connect(self.pasteImageRequested.emit)
        self.addAction(paste_image_action)

        delete_action = QAction("Delete", self)
        delete_action.setShortcut(Qt.Key.Key_Delete)
        delete_action.triggered.connect(self.deleteRequested.emit)
        self.addAction(delete_action)

        self.addSeparator()

        self._free_resize_action = QAction("Free Resize", self)
        self._free_resize_action.setCheckable(True)
        self._free_resize_action.toggled.connect(self.freeResizeToggled.emit)
        self.addAction(self._free_resize_action)

        self.addSeparator()

        self._zoom_spin = QSpinBox(self)
        self._zoom_spin.setRange(25, 400)
        self._zoom_spin.setSuffix("%")
        self._zoom_spin.setValue(100)
        self._zoom_spin.valueChanged.connect(lambda value: self.zoomChanged.emit(value / 100.0))
        self.addWidget(self._zoom_spin)

    def _build_style_controls(self) -> None:
        self._family_combo = QComboBox(self)
        self._family_combo.addItems(PDF_FONT_FAMILIES)
        self._family_combo.currentTextChanged.connect(self._emit_style_changed)
        self.addWidget(self._family_combo)

        self._size_spin = QSpinBox(self)
        self._size_spin.setRange(6, 144)
        self._size_spin.setValue(14)
        self._size_spin.valueChanged.connect(self._emit_style_changed)
        self.addWidget(self._size_spin)

        self._bold_action = QAction("Bold", self)
        self._bold_action.setCheckable(True)
        self._bold_action.toggled.connect(self._emit_style_changed)
        self.addAction(self._bold_action)

        self._italic_action = QAction("Italic", self)
        self._italic_action.setCheckable(True)
        self._italic_action.toggled.connect(self._emit_style_changed)
        self.addAction(self._italic_action)

        self._alignment_combo = QComboBox(self)
        self._alignment_combo.addItems(["Left", "Center", "Right"])
        self._alignment_combo.currentTextChanged.connect(self._emit_style_changed)
        self.addWidget(self._alignment_combo)

        self._color_button = QToolButton(self)
        self._color_button.setText("Color")
        self._color_button.clicked.connect(self._choose_color)
        self._update_color_button()
        self.addWidget(self._color_button)

    def _choose_color(self) -> None:
        color = QColorDialog.getColor(self._color, self, "Choose Text Color")
        if not color.isValid():
            return
        self._color = color
        self._update_color_button()
        self._emit_style_changed()

    def _update_color_button(self) -> None:
        self._color_button.setStyleSheet(
            f"QToolButton {{ border: 1px solid #c9c9c9; padding: 4px 8px; background: {self._color.name()}; color: #ffffff; }}"
        )

    def _emit_style_changed(self, *_args) -> None:
        if self._style_guard:
            return
        self.styleChanged.emit(self.current_style())