import unittest
from PIL import Image, ImageDraw, ImageOps

from maic.autonomous import _erase_pale_scan_specks, apply_maic_crop


class PeripheralScanSpecksTests(unittest.TestCase):
    def page(self, shade=200, x=910, dark=0):
        im = Image.new("RGB", (1000, 1500), "white" if dark == 0 else "black")
        ctx = ImageDraw.Draw(im)
        ctx.rectangle((40, 100, 950, 1390), outline=(dark, dark, dark), width=5)
        ctx.line((x, 70, x + 12, 76), fill=(shade, shade, shade), width=2)
        return im

    def test_erases_the_same_small_scratch_under_rotation(self):
        im = self.page()
        for angle, side in ((0, "top"), (90, "left"), (180, "bottom"), (270, "right")):
            with self.subTest(side=side):
                rotated = im.rotate(angle, expand=True)
                cleaned, edges = _erase_pale_scan_specks(rotated)
                self.assertEqual(edges, {side})
                restored = cleaned.rotate(-angle, expand=True)
                self.assertEqual(restored.crop((905, 65, 930, 81)).getextrema(), ((255, 255),)*3)
                self.assertEqual(restored.crop((0, 95, 1000, 1500)).tobytes(),
                                 im.crop((0, 95, 1000, 1500)).tobytes())
                self.assertEqual(im.getpixel((910, 70)), (200,)*3)

    def test_white_space_crop_moves_to_real_frame(self):
        im = self.page()
        _, bounds, _ = apply_maic_crop(im, preserved_margin_percent=.8, target_size=(1400, 1920))
        self.assertEqual(bounds["top"], 87)

    def test_preserves_dark_line_and_centered_mark(self):
        for im in (self.page(shade=70), self.page(x=480), self.page(shade=70, dark=255)):
            cleaned, edges = _erase_pale_scan_specks(im)
            self.assertFalse(edges)
            self.assertIs(cleaned, im)

    def test_does_not_act_without_a_frame_or_on_a_larger_mark(self):
        im = Image.new("RGB", (1000, 1500), "white")
        ImageDraw.Draw(im).line((910, 70, 922, 76), fill=(200,)*3, width=2)
        self.assertFalse(_erase_pale_scan_specks(im)[1])
        im = self.page()
        ImageDraw.Draw(im).line((862, 71, 932, 71), fill=(196,)*3, width=3)
        self.assertFalse(_erase_pale_scan_specks(im)[1])
