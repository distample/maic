import unittest
from unittest.mock import patch

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from maic import autonomous as a
from maic import models


class RuledFooterTripletTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        models._ensure_imports()

    def sheet(self, size, box, *, rule=True, below=False):
        im = Image.new("L", size, 255)
        x, y, X, Y = box
        d = ImageDraw.Draw(im)
        if rule:
            d.rectangle((x-8, y-15, X+8, y-12), fill=0)
        if below:
            d.rectangle((x-8, Y+5, X+8, size[1]-1), fill=0)
        return im

    def test_isolated_footer_and_outer_edge_of_spread(self):
        for size, box in [
            ((700,1000), [74,930,104,945]),
            ((1400,1000), [1293,930,1323,945]),
        ]:
            with self.subTest(size=size):
                self.assertTrue(a._is_ruled_outer_footer(self.sheet(size,box),box))

    def test_refuses_inner_seam_rendering_inside_art_and_missing_rule(self):
        size = (1400,1000)
        inner = [670,930,700,945]
        outer = [1293,930,1323,945]
        self.assertFalse(a._is_ruled_outer_footer(self.sheet(size,inner),inner))
        self.assertFalse(a._is_ruled_outer_footer(self.sheet(size,outer,below=True),outer))
        self.assertFalse(a._is_ruled_outer_footer(self.sheet(size,outer,rule=False),outer))

    def test_triplet_must_agree_at_multiple_scales(self):
        im = Image.new("L", (700,1000), 255)
        box = [74,930,104,945]
        cases = [
            ([("116", .96), ("", 0), ("116", .97), ("", 0)], ("116", .96)),
            ([("116", .96), ("", 0), ("", 0), ("", 0)], ("", 0.0)),
            ([("116", .96), ("116", .97), ("118", .97), ("", 0)], ("", 0.0)),
            ([("016", .96)] * 4, ("", 0.0)),
        ]
        for fake, want in cases:
            with self.subTest(fake=fake), patch.object(a,"_local_ocr_mask",return_value=object()), \
                    patch.object(a,"_mark_runs_off_the_sheet",return_value=False), \
                    patch.object(a,"_split_local_ocr_glyphs",return_value=[None]*3), \
                    patch.object(a,"_recognize_local_digit_group",side_effect=fake):
                self.assertEqual(a._read_ruled_footer_triplet(im,box,{}),want)

    def test_detector_uses_verified_outer_footer_and_respects_minimum(self):
        im = Image.new("L", (1400,1000), 255)
        box = [1293,930,1323,945]
        with patch.object(a,"_get_user_page_number_model",return_value={}), \
                patch.object(a,"_find_page_number_candidates",return_value=[{"id":"P01","box":box}]), \
                patch.object(a,"_recognize_local_digit_group",return_value=("",.97)), \
                patch.object(a,"_is_ruled_outer_footer",return_value=True), \
                patch.object(a,"_read_ruled_footer_triplet",return_value=("116",.95)):
            d = a.detect_page_numbers_locally(im,minimum_page_number=115)
            self.assertEqual(d["boxes"],[box])
            self.assertEqual(d["isolatedFooterBoxes"],[box])
            self.assertFalse(a.detect_page_numbers_locally(im,minimum_page_number=117)["has_page_number"])

    def test_synthetic_serif_folios_reach_normal_cleanup(self):
        font_path = Path("C:/Windows/Fonts/times.ttf")
        if not font_path.is_file():
            self.skipTest("Windows Times New Roman is not installed")
        font = ImageFont.truetype(str(font_path),19)
        for text,spread in (("101",False),("106",False),("167",False),("116",True)):
            with self.subTest(text=text,spread=spread):
                width = 1400 if spread else 700
                im = Image.new("RGB",(width,1000),"white")
                d = ImageDraw.Draw(im)
                d.line((71,929,width-71,929),fill="black",width=4)
                d.text((width-108 if spread else 80,933),text,font=font,fill=(16,16,16))
                out,count,decision = a.apply_maic_page_number_cleanup(im,artifact_profiles=[])
                self.assertEqual(count,1)
                self.assertEqual(list(decision["recognizedDigits"].values()),[text])
                self.assertTrue(any(x["ruledFooterTriplet"] for x in decision["decisions"]))
                x,y,X,Y = decision["boxes"][0]
                self.assertEqual(out.getpixel((x+1,y+1)),(255,255,255))
                self.assertEqual(out.crop((0,0,width,y)).tobytes(),im.crop((0,0,width,y)).tobytes())

    def test_includes_a_detached_baseline_mark_but_not_larger_ink(self):
        im = Image.new("L",(700,1000),255)
        d = ImageDraw.Draw(im)
        box = [74,930,130,960]
        d.rectangle((131,958,132,963),fill=0)
        gray = models.np.asarray(im)
        self.assertEqual(a._include_detached_footer_mark(box,gray),[74,930,134,965])
        d.rectangle((131,953,135,965),fill=0)
        self.assertEqual(a._include_detached_footer_mark(box,models.np.asarray(im)),box)
