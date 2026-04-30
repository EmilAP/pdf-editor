from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

import fitz

from app.objects import ImageOverlay, OverlayObject, PageTransform, TextOverlay, color_to_pdf, font_name_for_style


class PDFDocumentError(RuntimeError):
    """Raised when PDF operations fail."""


class EncryptedPDFError(PDFDocumentError):
    """Raised when the input document is encrypted and cannot be opened."""


class ExportError(PDFDocumentError):
    """Raised when exporting the edited PDF fails."""


@dataclass(frozen=True)
class RenderedPage:
    page_index: int
    image_bytes: bytes
    page_width: float
    page_height: float
    pixel_width: int
    pixel_height: int
    zoom: float

    @property
    def transform(self) -> PageTransform:
        return PageTransform(self.page_width, self.page_height, self.zoom)


class PDFDocument:
    def __init__(self) -> None:
        self.path: Path | None = None
        self._document: fitz.Document | None = None

    @property
    def is_loaded(self) -> bool:
        return self._document is not None

    @property
    def page_count(self) -> int:
        return 0 if self._document is None else self._document.page_count

    def open(self, path: str | Path) -> None:
        self.close()
        candidate = Path(path)
        try:
            document = fitz.open(candidate)
        except Exception as exc:
            raise PDFDocumentError(f"Failed to open PDF: {candidate}") from exc
        if document.needs_pass:
            document.close()
            raise EncryptedPDFError("Encrypted PDFs are not supported in this MVP.")
        self.path = candidate
        self._document = document

    def close(self) -> None:
        if self._document is not None:
            self._document.close()
        self._document = None
        self.path = None

    def page_label(self, page_index: int) -> str:
        return f"Page {page_index + 1}"

    def get_page_size(self, page_index: int) -> tuple[float, float]:
        page = self._require_document().load_page(page_index)
        rect = page.rect
        return rect.width, rect.height

    def render_page(self, page_index: int, zoom: float) -> RenderedPage:
        page = self._require_document().load_page(page_index)
        matrix = fitz.Matrix(zoom, zoom)
        pixmap = page.get_pixmap(matrix=matrix, alpha=False)
        rect = page.rect
        return RenderedPage(
            page_index=page_index,
            image_bytes=pixmap.tobytes("png"),
            page_width=rect.width,
            page_height=rect.height,
            pixel_width=pixmap.width,
            pixel_height=pixmap.height,
            zoom=zoom,
        )

    def export(self, destination: str | Path, overlays_by_page: dict[int, Sequence[OverlayObject]]) -> None:
        source_path = self.path
        if source_path is None:
            raise ExportError("No PDF is currently loaded.")
        destination_path = Path(destination)
        try:
            output = fitz.open(source_path)
            try:
                # Overlay objects are stored in PDF space, so export only needs direct insertion.
                for page_index in range(output.page_count):
                    page = output.load_page(page_index)
                    for overlay in overlays_by_page.get(page_index, []):
                        if isinstance(overlay, TextOverlay):
                            self._apply_text_overlay(page, overlay)
                        elif isinstance(overlay, ImageOverlay):
                            self._apply_image_overlay(page, overlay)
                output.save(destination_path, garbage=4, deflate=True)
            finally:
                output.close()
        except Exception as exc:
            raise ExportError(f"Failed to export PDF to {destination_path}") from exc

    def _apply_text_overlay(self, page: fitz.Page, overlay: TextOverlay) -> None:
        rect = fitz.Rect(overlay.x, overlay.y, overlay.x + overlay.width, overlay.y + overlay.height)
        alignment_map = {
            "left": fitz.TEXT_ALIGN_LEFT,
            "center": fitz.TEXT_ALIGN_CENTER,
            "right": fitz.TEXT_ALIGN_RIGHT,
        }
        font_name = font_name_for_style(overlay.font_family, overlay.bold, overlay.italic)
        kwargs = {
            "fontsize": max(1.0, overlay.font_size),
            "fontname": font_name,
            "color": color_to_pdf(overlay.color),
            "align": alignment_map.get(overlay.alignment, fitz.TEXT_ALIGN_LEFT),
        }
        try:
            page.insert_textbox(rect, overlay.content, **kwargs)
        except Exception:
            fallback = dict(kwargs)
            fallback["fontname"] = font_name_for_style("Helvetica", overlay.bold, overlay.italic)
            page.insert_textbox(rect, overlay.content, **fallback)

    def _apply_image_overlay(self, page: fitz.Page, overlay: ImageOverlay) -> None:
        rect = fitz.Rect(overlay.x, overlay.y, overlay.x + overlay.width, overlay.y + overlay.height)
        page.insert_image(
            rect,
            stream=overlay.image_bytes(),
            keep_proportion=overlay.keep_aspect_ratio,
        )

    def _require_document(self) -> fitz.Document:
        if self._document is None:
            raise PDFDocumentError("No PDF is currently loaded.")
        return self._document