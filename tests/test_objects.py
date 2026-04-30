import io

from PIL import Image

from app.objects import ImageOverlay, TextOverlay, overlay_from_dict


def build_test_png() -> bytes:
    image = Image.new("RGBA", (24, 12), (255, 0, 0, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_text_overlay_serialization_round_trip() -> None:
    overlay = TextOverlay(
        page_index=1,
        x=10.0,
        y=20.0,
        width=100.0,
        height=40.0,
        content="Hello",
        font_family="Times",
        font_size=18.0,
        color="#ff0000",
        bold=True,
        italic=False,
        alignment="center",
    )

    restored = overlay_from_dict(overlay.to_dict())

    assert isinstance(restored, TextOverlay)
    assert restored.to_dict() == overlay.to_dict()


def test_image_overlay_serialization_round_trip() -> None:
    overlay = ImageOverlay.from_bytes(
        page_index=0,
        x=5.0,
        y=6.0,
        width=80.0,
        height=40.0,
        image_bytes=build_test_png(),
        source_path="clipboard.png",
        keep_aspect_ratio=True,
    )

    restored = overlay_from_dict(overlay.to_dict())

    assert isinstance(restored, ImageOverlay)
    assert restored.to_dict() == overlay.to_dict()
    assert restored.image_bytes().startswith(b"\x89PNG")