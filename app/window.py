from __future__ import annotations

import io
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QAction, QGuiApplication, QImage, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QLabel,
    QStatusBar,
)

from app.canvas import PageCanvas
from app.objects import TextOverlay
from app.pdf_document import EncryptedPDFError, ExportError, PDFDocument, PDFDocumentError
from app.toolbar import EditorToolBar


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self._document = PDFDocument()
        self._toolbar = EditorToolBar(self)
        self._canvas = PageCanvas(self)
        self._page_list = QListWidget(self)
        self._status_label = QLabel("Open a PDF to start editing.")
        self.setWindowTitle("PDF Overlay Editor")
        self.resize(1400, 900)
        self._build_ui()
        self._connect_signals()

    def closeEvent(self, event) -> None:
        self._document.close()
        super().closeEvent(event)

    def _build_ui(self) -> None:
        self.addToolBar(self._toolbar)
        self.setCentralWidget(self._canvas)

        dock = QDockWidget("Pages", self)
        dock.setWidget(self._page_list)
        dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)

        status_bar = QStatusBar(self)
        status_bar.addPermanentWidget(self._status_label)
        self.setStatusBar(status_bar)
        self._build_menu()

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("File")

        open_action = QAction("Open PDF", self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self.open_pdf)
        file_menu.addAction(open_action)

        export_action = QAction("Export PDF", self)
        export_action.setShortcut(QKeySequence.StandardKey.SaveAs)
        export_action.triggered.connect(self.export_pdf)
        file_menu.addAction(export_action)

        edit_menu = self.menuBar().addMenu("Edit")

        delete_action = QAction("Delete Selected", self)
        delete_action.setShortcut(QKeySequence.StandardKey.Delete)
        delete_action.triggered.connect(self._canvas.delete_selected)
        edit_menu.addAction(delete_action)

        paste_action = QAction("Paste Image", self)
        paste_action.setShortcut(QKeySequence.StandardKey.Paste)
        paste_action.triggered.connect(self.paste_image)
        edit_menu.addAction(paste_action)

    def _connect_signals(self) -> None:
        self._toolbar.openRequested.connect(self.open_pdf)
        self._toolbar.exportRequested.connect(self.export_pdf)
        self._toolbar.addTextRequested.connect(self._canvas.begin_add_text)
        self._toolbar.addImageRequested.connect(self.insert_image)
        self._toolbar.pasteImageRequested.connect(self.paste_image)
        self._toolbar.deleteRequested.connect(self._canvas.delete_selected)
        self._toolbar.zoomChanged.connect(self._canvas.set_zoom)
        self._toolbar.styleChanged.connect(self._canvas.apply_text_style)
        self._toolbar.freeResizeToggled.connect(self._canvas.set_free_resize)

        self._page_list.currentRowChanged.connect(self._canvas.set_page_index)
        self._canvas.selectionChanged.connect(self._handle_selection_change)
        self._canvas.pageChanged.connect(self._sync_page_selection)
        self._canvas.zoomChanged.connect(self._handle_zoom_changed)

    def open_pdf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open PDF", "", "PDF Files (*.pdf)")
        if not path:
            return
        try:
            self._document.open(path)
        except EncryptedPDFError as exc:
            self._show_error("Open PDF", str(exc))
            return
        except PDFDocumentError as exc:
            self._show_error("Open PDF", str(exc))
            return

        self._canvas.load_document(self._document)
        self._populate_page_list()
        self._status_label.setText(f"Loaded {Path(path).name}")

    def export_pdf(self) -> None:
        if not self._document.is_loaded or self._document.path is None:
            self._show_error("Export PDF", "Open a PDF before exporting.")
            return
        destination, _ = QFileDialog.getSaveFileName(self, "Export PDF", "edited.pdf", "PDF Files (*.pdf)")
        if not destination:
            return
        if Path(destination).resolve() == self._document.path.resolve():
            self._show_error("Export PDF", "Choose a new filename so the original PDF stays unchanged.")
            return
        try:
            self._document.export(destination, self._canvas.overlays_by_page)
        except ExportError as exc:
            self._show_error("Export PDF", str(exc))
            return
        QMessageBox.information(self, "Export PDF", f"Exported edited PDF to {destination}")

    def insert_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Insert Image",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp)",
        )
        if not path:
            return
        try:
            self._canvas.insert_image_from_file(path)
        except Exception as exc:
            self._show_error("Insert Image", f"Failed to insert image: {exc}")

    def paste_image(self) -> None:
        clipboard = QGuiApplication.clipboard()
        image = clipboard.image()
        if image.isNull():
            self._show_error("Paste Image", "Clipboard does not contain an image.")
            return
        try:
            image_bytes = self._qimage_to_png_bytes(image)
            self._canvas.insert_image_bytes(image_bytes, source_path="clipboard.png")
        except Exception as exc:
            self._show_error("Paste Image", f"Failed to paste image: {exc}")

    def _populate_page_list(self) -> None:
        self._page_list.blockSignals(True)
        self._page_list.clear()
        for page_index in range(self._document.page_count):
            self._page_list.addItem(self._document.page_label(page_index))
        self._page_list.setCurrentRow(0)
        self._page_list.blockSignals(False)

    def _handle_selection_change(self, overlay) -> None:
        if isinstance(overlay, TextOverlay):
            self._toolbar.set_selected_text(overlay)
            self._status_label.setText(f"Selected text on page {overlay.page_index + 1}")
        elif overlay is None:
            if self._document.is_loaded:
                self._status_label.setText(f"Viewing page {self._canvas.current_page_index + 1}")
        else:
            self._status_label.setText(f"Selected {overlay.object_type} on page {overlay.page_index + 1}")

    def _sync_page_selection(self, page_index: int) -> None:
        self._page_list.blockSignals(True)
        self._page_list.setCurrentRow(page_index)
        self._page_list.blockSignals(False)
        self._status_label.setText(f"Viewing page {page_index + 1}")

    def _handle_zoom_changed(self, zoom: float) -> None:
        self._toolbar.set_zoom(zoom)
        if self._document.is_loaded:
            self._status_label.setText(f"Viewing page {self._canvas.current_page_index + 1} at {int(round(zoom * 100))}%")

    def _qimage_to_png_bytes(self, image: QImage) -> bytes:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        return bytes(buffer.data())

    def _show_error(self, title: str, message: str) -> None:
        QMessageBox.critical(self, title, message)