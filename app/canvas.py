from __future__ import annotations

from dataclasses import replace
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
)

from app.objects import ImageOverlay, OverlayObject, PageTransform, Rect, TextOverlay, TextStyle, load_image_file, normalize_image_bytes
from app.pdf_document import PDFDocument, RenderedPage


def rect_to_qrectf(rect: Rect) -> QRectF:
    return QRectF(rect.x, rect.y, rect.width, rect.height)


def qrectf_to_rect(rect: QRectF) -> Rect:
    return Rect(rect.x(), rect.y(), rect.width(), rect.height())


class EditableTextItem(QGraphicsTextItem):
    def __init__(self, owner: "TextOverlayItem") -> None:
        super().__init__(owner)
        self._owner = owner
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._owner.finish_editing()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._owner.finish_editing()
            return
        super().keyPressEvent(event)


class OverlayGraphicsItem(QGraphicsObject):
    itemChanged = Signal(object)

    handle_size = 8.0
    min_size = 24.0

    def __init__(self, model: OverlayObject, transform: PageTransform, page_bounds: QRectF) -> None:
        super().__init__()
        self.model = model
        self._transform = transform
        self._page_bounds = page_bounds
        scene_rect = transform.pdf_to_scene_rect(model.rect)
        self._rect = QRectF(0.0, 0.0, scene_rect.width, scene_rect.height)
        self._resize_handle: str | None = None
        self._resize_start_pos = QPointF()
        self._start_item_pos = QPointF()
        self._start_rect = QRectF(self._rect)
        self.setPos(scene_rect.x, scene_rect.y)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
            | QGraphicsItem.GraphicsItemFlag.ItemIsFocusable
            | QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape
        )
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setAcceptHoverEvents(True)

    def boundingRect(self) -> QRectF:
        margin = self.handle_size
        return self._rect.adjusted(-margin, -margin, margin, margin)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self._rect)
        return path

    def hoverMoveEvent(self, event) -> None:
        handle = self._handle_at(event.pos())
        if handle:
            cursor_map = {
                "top_left": Qt.CursorShape.SizeFDiagCursor,
                "bottom_right": Qt.CursorShape.SizeFDiagCursor,
                "top_right": Qt.CursorShape.SizeBDiagCursor,
                "bottom_left": Qt.CursorShape.SizeBDiagCursor,
            }
            self.setCursor(cursor_map[handle])
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor if self.isSelected() else Qt.CursorShape.ArrowCursor)
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        handle = self._handle_at(event.pos()) if self.isSelected() else None
        if handle:
            self._resize_handle = handle
            self._resize_start_pos = event.scenePos()
            self._start_item_pos = self.pos()
            self._start_rect = QRectF(self._rect)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._resize_handle is not None:
            delta = event.scenePos() - self._resize_start_pos
            new_pos, new_rect = self._compute_resize_geometry(delta)
            new_pos, new_rect = self.constrain_resize(new_pos, new_rect)
            self.prepareGeometryChange()
            self.setPos(new_pos)
            self._rect = new_rect
            self.on_rect_changed()
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._resize_handle is not None:
            self._resize_handle = None
            self.commit_geometry()
            event.accept()
            return
        super().mouseReleaseEvent(event)
        self.commit_geometry()

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and self.scene() and self._resize_handle is None:
            return self._clamp_position(value)
        return super().itemChange(change, value)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        self.paint_content(painter)
        if self.isSelected():
            self._paint_selection(painter)

    def paint_content(self, painter: QPainter) -> None:
        raise NotImplementedError

    def on_rect_changed(self) -> None:
        """Hook for child items to react to geometry changes."""

    def commit_geometry(self) -> None:
        scene_rect = Rect(self.pos().x(), self.pos().y(), self._rect.width(), self._rect.height())
        self.model.update_rect(self._transform.scene_to_pdf_rect(scene_rect))
        self.itemChanged.emit(self.model)

    def constrain_resize(self, pos: QPointF, rect: QRectF) -> tuple[QPointF, QRectF]:
        max_width = self._page_bounds.width() - pos.x()
        max_height = self._page_bounds.height() - pos.y()
        if pos.x() < 0:
            rect.setWidth(max(self.min_size, rect.width() + pos.x()))
            pos.setX(0)
        if pos.y() < 0:
            rect.setHeight(max(self.min_size, rect.height() + pos.y()))
            pos.setY(0)
        rect.setWidth(max(self.min_size, min(rect.width(), max_width)))
        rect.setHeight(max(self.min_size, min(rect.height(), max_height)))
        return pos, rect

    def _handle_at(self, pos: QPointF) -> str | None:
        for name, handle_rect in self._handle_rects().items():
            if handle_rect.contains(pos):
                return name
        return None

    def _handle_rects(self) -> dict[str, QRectF]:
        size = self.handle_size
        half = size / 2.0
        return {
            "top_left": QRectF(self._rect.left() - half, self._rect.top() - half, size, size),
            "top_right": QRectF(self._rect.right() - half, self._rect.top() - half, size, size),
            "bottom_left": QRectF(self._rect.left() - half, self._rect.bottom() - half, size, size),
            "bottom_right": QRectF(self._rect.right() - half, self._rect.bottom() - half, size, size),
        }

    def _compute_resize_geometry(self, delta: QPointF) -> tuple[QPointF, QRectF]:
        pos = QPointF(self._start_item_pos)
        rect = QRectF(self._start_rect)
        handle = self._resize_handle
        if handle == "bottom_right":
            rect.setWidth(max(self.min_size, self._start_rect.width() + delta.x()))
            rect.setHeight(max(self.min_size, self._start_rect.height() + delta.y()))
        elif handle == "bottom_left":
            width = max(self.min_size, self._start_rect.width() - delta.x())
            rect.setWidth(width)
            rect.setHeight(max(self.min_size, self._start_rect.height() + delta.y()))
            pos.setX(self._start_item_pos.x() + self._start_rect.width() - width)
        elif handle == "top_right":
            width = max(self.min_size, self._start_rect.width() + delta.x())
            height = max(self.min_size, self._start_rect.height() - delta.y())
            rect.setWidth(width)
            rect.setHeight(height)
            pos.setY(self._start_item_pos.y() + self._start_rect.height() - height)
        elif handle == "top_left":
            width = max(self.min_size, self._start_rect.width() - delta.x())
            height = max(self.min_size, self._start_rect.height() - delta.y())
            rect.setWidth(width)
            rect.setHeight(height)
            pos.setX(self._start_item_pos.x() + self._start_rect.width() - width)
            pos.setY(self._start_item_pos.y() + self._start_rect.height() - height)
        return pos, rect

    def _clamp_position(self, value: QPointF) -> QPointF:
        max_x = max(0.0, self._page_bounds.width() - self._rect.width())
        max_y = max(0.0, self._page_bounds.height() - self._rect.height())
        return QPointF(min(max(value.x(), 0.0), max_x), min(max(value.y(), 0.0), max_y))

    def _paint_selection(self, painter: QPainter) -> None:
        painter.save()
        painter.setPen(QPen(QColor("#1f6feb"), 1.5, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self._rect)
        painter.setBrush(QColor("#ffffff"))
        for handle_rect in self._handle_rects().values():
            painter.drawRect(handle_rect)
        painter.restore()


class TextOverlayItem(OverlayGraphicsItem):
    def __init__(self, model: TextOverlay, transform: PageTransform, page_bounds: QRectF) -> None:
        super().__init__(model, transform, page_bounds)
        self.model: TextOverlay
        self._text_item = EditableTextItem(self)
        self._text_item.setPos(0.0, 0.0)
        self._text_item.document().contentsChanged.connect(self._sync_content)
        self.apply_model_style()

    def paint_content(self, painter: QPainter) -> None:
        painter.save()
        painter.setPen(QPen(QColor("#999999"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self._rect)
        painter.restore()

    def on_rect_changed(self) -> None:
        self._text_item.setTextWidth(max(12.0, self._rect.width()))
        self._text_item.document().setPageSize(self._rect.size())

    def start_editing(self) -> None:
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
        self._text_item.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self._text_item.setFocus(Qt.FocusReason.MouseFocusReason)
        cursor = self._text_item.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self._text_item.setTextCursor(cursor)

    def finish_editing(self) -> None:
        self._text_item.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.commit_geometry()

    def mouseDoubleClickEvent(self, event) -> None:
        self.start_editing()
        event.accept()

    def apply_model_style(self) -> None:
        font = QFont(self.model.font_family)
        font.setPointSizeF(max(1.0, self.model.font_size * self._transform.zoom))
        font.setBold(self.model.bold)
        font.setItalic(self.model.italic)
        self._text_item.setFont(font)
        self._text_item.setDefaultTextColor(QColor(self.model.color))
        if self._text_item.toPlainText() != self.model.content:
            self._text_item.setPlainText(self.model.content)
        self._text_item.setTextWidth(max(12.0, self._rect.width()))
        self._text_item.document().setPageSize(self._rect.size())
        self._apply_alignment(self.model.alignment)

    def apply_style(self, style: TextStyle) -> None:
        self.model.apply_style(style)
        self.apply_model_style()
        self.commit_geometry()

    def _apply_alignment(self, alignment: str) -> None:
        cursor = self._text_item.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        block_format = QTextBlockFormat()
        mapping = {
            "left": Qt.AlignmentFlag.AlignLeft,
            "center": Qt.AlignmentFlag.AlignHCenter,
            "right": Qt.AlignmentFlag.AlignRight,
        }
        block_format.setAlignment(mapping.get(alignment, Qt.AlignmentFlag.AlignLeft))
        cursor.mergeBlockFormat(block_format)
        cursor.clearSelection()
        self._text_item.setTextCursor(cursor)

    def _sync_content(self) -> None:
        self.model.content = self._text_item.toPlainText()
        self.itemChanged.emit(self.model)


class ImageOverlayItem(OverlayGraphicsItem):
    def __init__(
        self,
        model: ImageOverlay,
        transform: PageTransform,
        page_bounds: QRectF,
        free_resize_getter: Callable[[], bool],
    ) -> None:
        super().__init__(model, transform, page_bounds)
        self.model: ImageOverlay
        self._free_resize_getter = free_resize_getter
        self._pixmap = QPixmap()
        self._pixmap.loadFromData(model.image_bytes(), "PNG")

    def paint_content(self, painter: QPainter) -> None:
        if not self._pixmap.isNull():
            painter.drawPixmap(self._rect.toRect(), self._pixmap)

    def constrain_resize(self, pos: QPointF, rect: QRectF) -> tuple[QPointF, QRectF]:
        if not self._free_resize_getter() and self._start_rect.height() > 0:
            aspect_ratio = self._start_rect.width() / self._start_rect.height()
            width = max(self.min_size, rect.width())
            height = max(self.min_size, width / aspect_ratio)
            right = pos.x() + rect.width()
            bottom = pos.y() + rect.height()
            rect.setWidth(width)
            rect.setHeight(height)
            if self._resize_handle in {"top_left", "bottom_left"}:
                pos.setX(right - width)
            if self._resize_handle in {"top_left", "top_right"}:
                pos.setY(bottom - height)
        constrained_pos, constrained_rect = super().constrain_resize(pos, rect)
        return constrained_pos, constrained_rect

    def commit_geometry(self) -> None:
        self.model.keep_aspect_ratio = not self._free_resize_getter()
        super().commit_geometry()


class PageCanvas(QGraphicsView):
    selectionChanged = Signal(object)
    pageChanged = Signal(int)
    zoomChanged = Signal(float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self._background_item: QGraphicsPixmapItem | None = None
        self._document: PDFDocument | None = None
        self._rendered_page: RenderedPage | None = None
        self._page_index = 0
        self._zoom = 1.0
        self._pending_add_text = False
        self._default_text_style = TextStyle()
        self._free_resize = False
        self.overlays_by_page: dict[int, list[OverlayObject]] = {}
        self.setScene(self._scene)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self._scene.selectionChanged.connect(self._emit_selection_change)

    @property
    def current_page_index(self) -> int:
        return self._page_index

    @property
    def zoom(self) -> float:
        return self._zoom

    def load_document(self, document: PDFDocument) -> None:
        self._document = document
        self._page_index = 0
        self._zoom = 1.0
        self.overlays_by_page = {page_index: [] for page_index in range(document.page_count)}
        self._render_page()
        self.pageChanged.emit(self._page_index)
        self.zoomChanged.emit(self._zoom)

    def clear_document(self) -> None:
        self._document = None
        self._rendered_page = None
        self._scene.clear()
        self.overlays_by_page.clear()

    def set_page_index(self, page_index: int) -> None:
        if self._document is None:
            return
        if not 0 <= page_index < self._document.page_count:
            return
        self._page_index = page_index
        self._render_page()
        self.pageChanged.emit(self._page_index)

    def set_zoom(self, zoom: float) -> None:
        zoom = max(0.25, min(4.0, zoom))
        if abs(self._zoom - zoom) < 0.001:
            return
        self._zoom = zoom
        if self._document is not None:
            self._render_page()
        self.zoomChanged.emit(self._zoom)

    def zoom_in(self) -> None:
        self.set_zoom(round(self._zoom + 0.25, 2))

    def zoom_out(self) -> None:
        self.set_zoom(round(self._zoom - 0.25, 2))

    def begin_add_text(self) -> None:
        if self._document is not None:
            self._pending_add_text = True
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)

    def insert_image_from_file(self, path: str) -> None:
        image_bytes, _, _ = load_image_file(path)
        self.insert_image_bytes(image_bytes, source_path=path)

    def insert_image_bytes(self, image_bytes: bytes, source_path: str | None = None) -> None:
        if self._document is None or self._rendered_page is None:
            raise ValueError("Open a PDF before inserting images.")
        normalized_bytes, width_px, height_px = normalize_image_bytes(image_bytes)
        page_width = self._rendered_page.page_width
        page_height = self._rendered_page.page_height
        width = min(page_width * 0.35, float(width_px))
        height = width * (height_px / max(1.0, float(width_px)))
        if height > page_height * 0.35:
            scale = (page_height * 0.35) / height
            width *= scale
            height *= scale
        x = max(12.0, (page_width - width) / 2.0)
        y = max(12.0, (page_height - height) / 2.0)
        model = ImageOverlay.from_bytes(
            page_index=self._page_index,
            x=x,
            y=y,
            width=width,
            height=height,
            image_bytes=normalized_bytes,
            source_path=source_path,
            keep_aspect_ratio=not self._free_resize,
        )
        self.overlays_by_page[self._page_index].append(model)
        item = self._create_item_for_model(model)
        self._scene.addItem(item)
        item.setSelected(True)
        self._emit_selection_change()

    def delete_selected(self) -> None:
        for item in list(self._scene.selectedItems()):
            if isinstance(item, OverlayGraphicsItem):
                overlays = self.overlays_by_page.get(self._page_index, [])
                self.overlays_by_page[self._page_index] = [overlay for overlay in overlays if overlay.object_id != item.model.object_id]
                self._scene.removeItem(item)
        self._emit_selection_change()

    def apply_text_style(self, style: TextStyle) -> None:
        self._default_text_style = style
        selected = self.selected_overlay()
        if isinstance(selected, TextOverlay):
            item = self._selected_overlay_item()
            if isinstance(item, TextOverlayItem):
                item.apply_style(style)

    def set_free_resize(self, enabled: bool) -> None:
        self._free_resize = enabled

    def selected_overlay(self) -> OverlayObject | None:
        item = self._selected_overlay_item()
        return None if item is None else item.model

    def mousePressEvent(self, event) -> None:
        if self._pending_add_text and self._rendered_page is not None:
            item = self.itemAt(event.position().toPoint())
            if not isinstance(item, OverlayGraphicsItem):
                scene_pos = self.mapToScene(event.position().toPoint())
                if self.sceneRect().contains(scene_pos):
                    self._create_text_overlay(scene_pos)
                    self._pending_add_text = False
                    self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            self.delete_selected()
            event.accept()
            return
        super().keyPressEvent(event)

    def _create_text_overlay(self, scene_pos: QPointF) -> None:
        transform = self._require_transform()
        page_x, page_y = transform.scene_to_pdf_point(scene_pos.x(), scene_pos.y())
        width = 180.0
        height = 72.0
        x = min(max(0.0, page_x), max(0.0, transform.page_width - width))
        y = min(max(0.0, page_y), max(0.0, transform.page_height - height))
        width = min(width, transform.page_width - x)
        height = min(height, transform.page_height - y)
        model = TextOverlay(
            page_index=self._page_index,
            x=x,
            y=y,
            width=max(72.0, width),
            height=max(36.0, height),
            content="Text",
            font_family=self._default_text_style.font_family,
            font_size=self._default_text_style.font_size,
            color=self._default_text_style.color,
            bold=self._default_text_style.bold,
            italic=self._default_text_style.italic,
            alignment=self._default_text_style.alignment,
        )
        self.overlays_by_page[self._page_index].append(model)
        item = self._create_item_for_model(model)
        self._scene.addItem(item)
        item.setSelected(True)
        if isinstance(item, TextOverlayItem):
            item.start_editing()
        self._emit_selection_change()

    def _render_page(self) -> None:
        document = self._document
        if document is None:
            return
        rendered_page = document.render_page(self._page_index, self._zoom)
        self._rendered_page = rendered_page
        self._scene.clear()
        image = QImage.fromData(rendered_page.image_bytes, "PNG")
        pixmap = QPixmap.fromImage(image)
        self._background_item = self._scene.addPixmap(pixmap)
        self._background_item.setZValue(-100.0)
        self._scene.setSceneRect(QRectF(0.0, 0.0, rendered_page.pixel_width, rendered_page.pixel_height))
        for overlay in self.overlays_by_page.get(self._page_index, []):
            self._scene.addItem(self._create_item_for_model(overlay))
        self._emit_selection_change()

    def _create_item_for_model(self, overlay: OverlayObject) -> OverlayGraphicsItem:
        transform = self._require_transform()
        page_bounds = self.sceneRect()
        if isinstance(overlay, TextOverlay):
            item = TextOverlayItem(overlay, transform, page_bounds)
        elif isinstance(overlay, ImageOverlay):
            item = ImageOverlayItem(overlay, transform, page_bounds, self._get_free_resize)
        else:
            raise TypeError(f"Unsupported overlay type: {type(overlay)!r}")
        item.itemChanged.connect(self._handle_item_changed)
        return item

    def _handle_item_changed(self, overlay: OverlayObject) -> None:
        overlays = self.overlays_by_page.get(overlay.page_index, [])
        for index, candidate in enumerate(overlays):
            if candidate.object_id == overlay.object_id:
                overlays[index] = overlay
                break
        self._emit_selection_change()

    def _selected_overlay_item(self) -> OverlayGraphicsItem | None:
        for item in self._scene.selectedItems():
            if isinstance(item, OverlayGraphicsItem):
                return item
        return None

    def _emit_selection_change(self) -> None:
        self.selectionChanged.emit(self.selected_overlay())

    def _get_free_resize(self) -> bool:
        return self._free_resize

    def _require_transform(self) -> PageTransform:
        if self._rendered_page is None:
            raise RuntimeError("No page is currently rendered.")
        return self._rendered_page.transform