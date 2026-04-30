from __future__ import annotations

import base64
import io
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from PIL import Image

ObjectType = Literal["text", "image"]
TextAlignment = Literal["left", "center", "right"]

PDF_FONT_FAMILIES = ("Helvetica", "Times", "Courier")
DEFAULT_FONT_FAMILY = PDF_FONT_FAMILIES[0]
DEFAULT_FONT_SIZE = 14.0
DEFAULT_TEXT_COLOR = "#111111"


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float

    def normalized(self) -> "Rect":
        width = max(1.0, self.width)
        height = max(1.0, self.height)
        return Rect(self.x, self.y, width, height)


@dataclass
class TextStyle:
    font_family: str = DEFAULT_FONT_FAMILY
    font_size: float = DEFAULT_FONT_SIZE
    color: str = DEFAULT_TEXT_COLOR
    bold: bool = False
    italic: bool = False
    alignment: TextAlignment = "left"

    def to_dict(self) -> dict[str, Any]:
        return {
            "font_family": self.font_family,
            "font_size": self.font_size,
            "color": self.color,
            "bold": self.bold,
            "italic": self.italic,
            "alignment": self.alignment,
        }


@dataclass(frozen=True)
class PageTransform:
    page_width: float
    page_height: float
    zoom: float

    # PyMuPDF and the scene both use a top-left origin, so the transform is a scale only.
    def pdf_to_scene_point(self, x: float, y: float) -> tuple[float, float]:
        return x * self.zoom, y * self.zoom

    def scene_to_pdf_point(self, x: float, y: float) -> tuple[float, float]:
        return x / self.zoom, y / self.zoom

    def pdf_to_scene_rect(self, rect: Rect) -> Rect:
        return Rect(
            rect.x * self.zoom,
            rect.y * self.zoom,
            rect.width * self.zoom,
            rect.height * self.zoom,
        )

    def scene_to_pdf_rect(self, rect: Rect) -> Rect:
        return Rect(
            rect.x / self.zoom,
            rect.y / self.zoom,
            rect.width / self.zoom,
            rect.height / self.zoom,
        )


@dataclass
class OverlayObject:
    page_index: int
    object_type: ObjectType
    x: float
    y: float
    width: float
    height: float
    object_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def rect(self) -> Rect:
        return Rect(self.x, self.y, self.width, self.height)

    def update_rect(self, rect: Rect) -> None:
        normalized = rect.normalized()
        self.x = normalized.x
        self.y = normalized.y
        self.width = normalized.width
        self.height = normalized.height

    def base_dict(self) -> dict[str, Any]:
        return {
            "object_id": self.object_id,
            "page_index": self.page_index,
            "object_type": self.object_type,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
        }


@dataclass
class TextOverlay(OverlayObject):
    content: str = ""
    font_family: str = DEFAULT_FONT_FAMILY
    font_size: float = DEFAULT_FONT_SIZE
    color: str = DEFAULT_TEXT_COLOR
    bold: bool = False
    italic: bool = False
    alignment: TextAlignment = "left"

    def __init__(
        self,
        page_index: int,
        x: float,
        y: float,
        width: float,
        height: float,
        content: str = "Text",
        font_family: str = DEFAULT_FONT_FAMILY,
        font_size: float = DEFAULT_FONT_SIZE,
        color: str = DEFAULT_TEXT_COLOR,
        bold: bool = False,
        italic: bool = False,
        alignment: TextAlignment = "left",
        object_id: str | None = None,
    ) -> None:
        super().__init__(page_index, "text", x, y, width, height, object_id or uuid.uuid4().hex)
        self.content = content
        self.font_family = font_family
        self.font_size = font_size
        self.color = color
        self.bold = bold
        self.italic = italic
        self.alignment = alignment

    @property
    def style(self) -> TextStyle:
        return TextStyle(
            font_family=self.font_family,
            font_size=self.font_size,
            color=self.color,
            bold=self.bold,
            italic=self.italic,
            alignment=self.alignment,
        )

    def apply_style(self, style: TextStyle) -> None:
        self.font_family = style.font_family
        self.font_size = style.font_size
        self.color = style.color
        self.bold = style.bold
        self.italic = style.italic
        self.alignment = style.alignment

    def to_dict(self) -> dict[str, Any]:
        data = self.base_dict()
        data.update(
            {
                "content": self.content,
                "font_family": self.font_family,
                "font_size": self.font_size,
                "color": self.color,
                "bold": self.bold,
                "italic": self.italic,
                "alignment": self.alignment,
            }
        )
        return data


@dataclass
class ImageOverlay(OverlayObject):
    image_data_base64: str = ""
    source_path: str | None = None
    keep_aspect_ratio: bool = True

    def __init__(
        self,
        page_index: int,
        x: float,
        y: float,
        width: float,
        height: float,
        image_data_base64: str,
        source_path: str | None = None,
        keep_aspect_ratio: bool = True,
        object_id: str | None = None,
    ) -> None:
        super().__init__(page_index, "image", x, y, width, height, object_id or uuid.uuid4().hex)
        self.image_data_base64 = image_data_base64
        self.source_path = source_path
        self.keep_aspect_ratio = keep_aspect_ratio

    def image_bytes(self) -> bytes:
        return base64.b64decode(self.image_data_base64.encode("ascii"))

    def to_dict(self) -> dict[str, Any]:
        data = self.base_dict()
        data.update(
            {
                "image_data_base64": self.image_data_base64,
                "source_path": self.source_path,
                "keep_aspect_ratio": self.keep_aspect_ratio,
            }
        )
        return data

    @classmethod
    def from_bytes(
        cls,
        *,
        page_index: int,
        x: float,
        y: float,
        width: float,
        height: float,
        image_bytes: bytes,
        source_path: str | None = None,
        keep_aspect_ratio: bool = True,
        object_id: str | None = None,
    ) -> "ImageOverlay":
        normalized_bytes, _, _ = normalize_image_bytes(image_bytes)
        return cls(
            page_index=page_index,
            x=x,
            y=y,
            width=width,
            height=height,
            image_data_base64=base64.b64encode(normalized_bytes).decode("ascii"),
            source_path=source_path,
            keep_aspect_ratio=keep_aspect_ratio,
            object_id=object_id,
        )


def overlay_from_dict(data: dict[str, Any]) -> OverlayObject:
    object_type = data["object_type"]
    if object_type == "text":
        return TextOverlay(
            page_index=data["page_index"],
            x=data["x"],
            y=data["y"],
            width=data["width"],
            height=data["height"],
            content=data.get("content", ""),
            font_family=data.get("font_family", DEFAULT_FONT_FAMILY),
            font_size=data.get("font_size", DEFAULT_FONT_SIZE),
            color=data.get("color", DEFAULT_TEXT_COLOR),
            bold=data.get("bold", False),
            italic=data.get("italic", False),
            alignment=data.get("alignment", "left"),
            object_id=data.get("object_id"),
        )
    if object_type == "image":
        return ImageOverlay(
            page_index=data["page_index"],
            x=data["x"],
            y=data["y"],
            width=data["width"],
            height=data["height"],
            image_data_base64=data["image_data_base64"],
            source_path=data.get("source_path"),
            keep_aspect_ratio=data.get("keep_aspect_ratio", True),
            object_id=data.get("object_id"),
        )
    raise ValueError(f"Unsupported overlay object type: {object_type}")


def normalize_image_bytes(image_bytes: bytes) -> tuple[bytes, int, int]:
    with Image.open(io.BytesIO(image_bytes)) as image:
        converted = image.convert("RGBA")
        width, height = converted.size
        buffer = io.BytesIO()
        converted.save(buffer, format="PNG")
        return buffer.getvalue(), width, height


def load_image_file(path: str | Path) -> tuple[bytes, int, int]:
    return normalize_image_bytes(Path(path).read_bytes())


def color_to_pdf(color_hex: str) -> tuple[float, float, float]:
    value = color_hex.lstrip("#")
    if len(value) != 6:
        return 0.0, 0.0, 0.0
    red = int(value[0:2], 16) / 255.0
    green = int(value[2:4], 16) / 255.0
    blue = int(value[4:6], 16) / 255.0
    return red, green, blue


def font_name_for_style(font_family: str, bold: bool, italic: bool) -> str:
    family = font_family if font_family in PDF_FONT_FAMILIES else DEFAULT_FONT_FAMILY
    mapping = {
        ("Helvetica", False, False): "Helvetica",
        ("Helvetica", True, False): "Helvetica-Bold",
        ("Helvetica", False, True): "Helvetica-Oblique",
        ("Helvetica", True, True): "Helvetica-BoldOblique",
        ("Times", False, False): "Times-Roman",
        ("Times", True, False): "Times-Bold",
        ("Times", False, True): "Times-Italic",
        ("Times", True, True): "Times-BoldItalic",
        ("Courier", False, False): "Courier",
        ("Courier", True, False): "Courier-Bold",
        ("Courier", False, True): "Courier-Oblique",
        ("Courier", True, True): "Courier-BoldOblique",
    }
    return mapping[(family, bold, italic)]