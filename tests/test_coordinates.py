from app.objects import PageTransform, Rect


def test_page_transform_round_trip_for_points() -> None:
    transform = PageTransform(page_width=612.0, page_height=792.0, zoom=1.75)
    scene_x, scene_y = transform.pdf_to_scene_point(144.0, 288.0)

    assert scene_x == 252.0
    assert scene_y == 504.0

    pdf_x, pdf_y = transform.scene_to_pdf_point(scene_x, scene_y)

    assert pdf_x == 144.0
    assert pdf_y == 288.0


def test_page_transform_round_trip_for_rectangles() -> None:
    transform = PageTransform(page_width=500.0, page_height=500.0, zoom=2.0)
    rect = Rect(12.5, 48.0, 120.0, 64.0)

    scene_rect = transform.pdf_to_scene_rect(rect)

    assert scene_rect == Rect(25.0, 96.0, 240.0, 128.0)
    assert transform.scene_to_pdf_rect(scene_rect) == rect