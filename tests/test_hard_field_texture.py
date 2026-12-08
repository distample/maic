import unittest

import numpy as np
from PIL import Image

from maic._image_pipeline import _pad_to_canvas_base


class HardFieldTextureTests(unittest.TestCase):
    def page(self, right=True):
        source = np.full((600, 800), 255, dtype=np.uint8)
        source[300:] = 0
        x = np.arange(800)
        source[299] = np.take([220, 180, 105, 175, 245], x % 5)
        source[300] = np.take([120, 95, 45, 65, 103], x % 5)
        if not right:
            source[299:301, -80:] = [[180], [65]]
        return source

    def render(self, source):
        return np.asarray(_pad_to_canvas_base(
            Image.fromarray(source), (860, 600), Image.Resampling.LANCZOS,
            "white", edge_padding=True,
        ))

    def test_repeats_dot_phase_to_both_sides_without_changing_interior(self):
        source = self.page()
        result = self.render(source)
        np.testing.assert_array_equal(result[:, 30:830], source)
        for side in (result[299:301, :30], result[299:301, -30:]):
            np.testing.assert_array_equal(side, source[299:301, :30])

    def test_falls_back_to_solid_continuation_if_only_one_side_confirms(self):
        result = self.render(self.page(right=False))
        self.assertTrue(np.all(np.std(result[299:301, :30], axis=1) == 0))
