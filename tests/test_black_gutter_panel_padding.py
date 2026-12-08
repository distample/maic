import numpy as np
from PIL import Image, ImageOps
from maic._image_pipeline import _black_gutter_panel_padding, resize_to_device


def _page(*, mixed=False, thin=False):
    a = np.zeros((500, 340), np.uint8)
    a[:275, 10:] = 245
    a[278 if thin else 295:486, 12:309] = 230
    if mixed:
        a[:278, :6] = 255
    return Image.fromarray(a)


def test_black_gutter_centres_lower_frames_on_both_sides():
    for flip in (False, True):
        page = ImageOps.mirror(_page()) if flip else _page()
        offset, (left, right) = _black_gutter_panel_padding(page, (380, 500))
        assert abs(left + offset - (379 - right - offset)) <= 1
        assert (offset < 20) if flip else (offset > 20)
        rendered = np.asarray(resize_to_device(page, (380, 500), fill="black", edge_padding=True))
        assert np.array_equal(rendered[:, offset:offset + 340], np.asarray(page))
        assert not rendered[:, :offset].any() and not rendered[:, offset + 340:].any()


def test_mixed_field_and_thin_separator_do_not_get_black_override():
    for page in (_page(mixed=True), _page(thin=True)):
        assert _black_gutter_panel_padding(page, (380, 500)) is None
