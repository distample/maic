import numpy as np
from PIL import Image, ImageOps
from maic import _image_pipeline as pipeline


def sample():
    page = np.zeros((500, 340), np.uint8)
    page[:280, 30:-30] = 210
    # Printed panel screen, with progressively smaller black islands.
    rng = np.random.default_rng(22)
    density = np.linspace(.1, .96, 140)[:, None]
    page[360:, :135] = np.where(rng.random((140, 135)) < density, 255, 0)
    page[-25:, :135] = 255
    return Image.fromarray(page)


def test_screened_panel_uses_solid_outer_field_on_either_side():
    for side, page in (("left", sample()), ("right", ImageOps.mirror(sample()))):
        assert pipeline._bleed_panel_padding_color(page, side) == 0


def test_actual_smooth_gradient_is_not_treated_as_panel_art():
    page = np.array(sample())
    page[360:, :135] = np.linspace(0, 255, 140, dtype=np.uint8)[:, None]
    assert pipeline._bleed_panel_padding_color(Image.fromarray(page), "left") is None


def test_white_to_black_field_keeps_existing_padding_logic():
    page = np.array(sample())
    page[360:, -12:] = 255
    assert pipeline._bleed_panel_padding_color(Image.fromarray(page), "left") is None
