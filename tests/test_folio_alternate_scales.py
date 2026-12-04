import unittest
from unittest.mock import patch
from PIL import Image
from maic import autonomous as o


class AlternateScaleFolioTests(unittest.TestCase):
    def run_ocr(self, readings):
        with (patch.object(o, "_local_ocr_mask", return_value=object()),
              patch.object(o, "_mark_runs_off_the_sheet", return_value=False),
              patch.object(o, "_split_local_ocr_glyphs", return_value=[None] * 3),
              patch.object(o, "_recognize_local_digit_group", side_effect=readings) as ocr):
            result = o._recognize_scaled_isolated_folio(
                Image.new("L", (160, 130), "white"), [16, 56, 86, 92], None,
            )
            return result, ocr.call_count

    def test_alternate_scale_consensus_only_after_incomplete_primary(self):
        self.assertEqual(self.run_ocr([("", 0.0), ("176", 0.91), ("176", 0.966), ("176", 0.975)]),
                         (("176", 0.966), 4))

    def test_primary_consensus_keeps_fast_path(self):
        self.assertEqual(self.run_ocr([("176", 0.966), ("176", 0.975)]),
                         (("176", 0.966), 2))

    def test_conflicting_valid_primary_pair_vetoes_alternate(self):
        self.assertEqual(self.run_ocr([("175", 0.966), ("176", 0.975)]), (("", 0.0), 2))

    def test_alternate_must_agree_with_any_valid_primary(self):
        self.assertEqual(self.run_ocr([("", 0.0), ("175", 0.95), ("176", 0.966), ("176", 0.975)]),
                         (("", 0.0), 4))

    def test_alternate_needs_two_valid_same_readings(self):
        for pair in [[("176", 0.922), ("175", 0.925)], [("176", 0.922), ("176", 0.915)]]:
            with self.subTest(pair=pair):
                self.assertEqual(self.run_ocr([("", 0.0), ("", 0.0), *pair]), (("", 0.0), 4))
