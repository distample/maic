"""Regression tests for one-sided black framing, through the shared native renderer."""
import io
from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageDraw, ImageOps

from maic._frame_center import plan_corner_frame
from maic._page_groups import _pages_from_file


class CornerFrameCenterTests(unittest.TestCase):
    def make_page(self, *, corner=True, asymmetric=True):
        im = Image.new("RGB", (1070, 1600), "black")
        draw = ImageDraw.Draw(im)
        if corner:
            for y in range(1300, 1600):
                for x in range(200):
                    v = max(0, min(250, (y-1300)*2-2*x))
                    if v:
                        draw.point((x,y), fill=(v,v,v))
        left = 116 if asymmetric else 62
        for t,b in ((136,415),(441,801),(829,1470)):
            draw.rectangle((left,t,1008,b), fill=(220,220,220))
        return im

    def test_native_page_centers_frames_and_keeps_the_corner(self):
        for mirror in (False, True):
            with self.subTest(mirror=mirror), tempfile.TemporaryDirectory() as tmp:
                source=self.make_page()
                if mirror:
                    source=ImageOps.mirror(source)
                path=Path(tmp)/"input.png"
                source.save(path)
                logs=[]
                pages=_pages_from_file(str(path),"input.png",canvas=(1400,1920),resize=True,
                                      crop=True,margin_pct=.8,quality=94,log_fn=logs.append)
                self.assertEqual(len(pages),1)
                self.assertTrue(any("centered the outer frames" in log for log in logs))
                img=Image.open(io.BytesIO(pages[0]["data"])).convert("L")
                row=img.crop((0,300,1400,301)).point(lambda p:255 if p>100 else 0)
                left,_,right,_=row.getbbox()
                self.assertLessEqual(abs(left-(1400-right)),3)
                self.assertGreater(img.getpixel((1399 if mirror else 0,1919)),180)
                self.assertLess(img.getpixel((0 if mirror else 1399,1919)),10)

    def test_tight_crop_preserves_a_visible_corner_gradient(self):
        from maic._frame_center import render_corner_frame
        image = self.make_page()
        draw = ImageDraw.Draw(image)
        for y in range(1220, 1600):
            for x in range(100):
                v = max(0, min(240, (y-1220)-2*x))
                if v:
                    draw.point((x, y), fill=(v, v, v))
        canvas = (1400, 1920)
        box, width, height, x = plan = plan_corner_frame(image, canvas, .8)
        self.assertGreater(box[1], .04)
        self.assertLess(box[3], .96)
        self.assertLess(box[1] * image.height, 136)
        self.assertGreater(box[3] * image.height, 1470)
        output = render_corner_frame(image, canvas, plan, Image.Resampling.LANCZOS)
        row = output.convert("L").crop((0, 240, 1400, 241)).point(lambda p: 255 if p>100 else 0)
        left, _, right, _ = row.getbbox()
        self.assertLessEqual(abs(left - (1400-right)), 4)
        self.assertLess(left, 115)
        self.assertGreater(output.crop((0, 1888, 40, 1920)).convert("L").getextrema()[1], 65)


        # At the wider viewport, require real padding, but only on the side
        # without the visible gradient. Exercise the mirrored case as well.
        for mirrored in (False, True):
            source = ImageOps.mirror(image) if mirrored else image
            canvas = (1440, 1920)
            plan = plan_corner_frame(source, canvas, .8)
            _, width, _, x = plan
            self.assertLess(width, canvas[0])
            self.assertEqual(x, canvas[0]-width if mirrored else 0)
            output = render_corner_frame(source, canvas, plan, Image.Resampling.LANCZOS)
            edge = 1439 if mirrored else 0
            self.assertGreater(max(output.getpixel((edge,y))[0] for y in range(1850,1920)), 65)

    def test_reject_plain_black_centered_and_full_bleed_pages(self):
        canvas=(1400,1920)
        self.assertIsNone(plan_corner_frame(self.make_page(corner=False),canvas,.8))
        self.assertIsNone(plan_corner_frame(self.make_page(asymmetric=False),canvas,.8))
        page=self.make_page()
        ImageDraw.Draw(page).rectangle((0,300,120,1000),fill="white")
        self.assertIsNone(plan_corner_frame(page,canvas,.8))

    def test_does_not_override_no_padding_or_explicit_border_color(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"input.png"
            self.make_page().save(path)
            for opts in (dict(no_padding=True),dict(borders_color="white")):
                logs=[]
                _pages_from_file(str(path),"input.png",canvas=(1400,1920),resize=True,
                                 crop=True,margin_pct=.8,log_fn=logs.append,**opts)
                self.assertFalse(any("centered the outer frames" in log for log in logs))


if __name__ == "__main__":
    unittest.main()
