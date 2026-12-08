"""Tests for the device-canvas rules shared by the KCC path and the native one.

These reproduce decisions that today live inside KCC's ``ComicPage``: what size
a page ends up, and whether a wide page is one page or two.  The numbers are
taken from a real MAiC build of Kemono-jihen-01 (KPW12, 1272x1696), so a change
that breaks parity with the shipping pipeline shows up here rather than on a
device.
"""

import unittest

from PIL import Image

from maic._image_pipeline import (
    add_black_fold_preview_signal,
    _gradient_side_extension,
    _padding_gradient_side_depths,
    custom_split_plan,
    page_render_canvas,
    detect_fill,
    match_split_join,
    pad_to_even,
    resize_to_device,
    uniform_padding_color,
    rotate_page,
    split_at,
    split_spread,
    spread_plan,
    spread_preview_edge_metrics,
    spread_preview_likely,
    spread_preview_likely_from_metrics,
)

KPW12 = (1272, 1696)


def _page(width, height, color=(40, 40, 40)):
    return Image.new("RGB", (width, height), color)


def _framed_page(width, height, margin=8, color=(40, 40, 40)):
    """A page carrying the white margin the MAiC crop preserves around it."""
    page = Image.new("RGB", (width, height), (255, 255, 255))
    page.paste(Image.new("RGB", (width - 2 * margin, height - 2 * margin), color),
               (margin, margin))
    return page


def _top_margin(image):
    """How many blank rows the page still has above its content."""
    pixels = image.convert("L")
    for y in range(pixels.height):
        if pixels.crop((0, y, pixels.width, y + 1)).getextrema()[0] < 245:
            return y
    return pixels.height


class ResizeTests(unittest.TestCase):
    def test_only_uniform_canonical_margins_are_locked_before_neural_processing(self):
        canvas = (140, 200)
        for color in ('white', 'black'):
            with self.subTest(color=color):
                self.assertEqual(uniform_padding_color(Image.new('RGB', (100, 200), color),
                                                       canvas, fill=color), color)
        for color in ((120, 120, 120), (26, 16, 4), (20, 90, 50)):
            with self.subTest(color=color):
                self.assertIsNone(uniform_padding_color(Image.new('RGB', (100, 200), color),
                                                        canvas, fill='black'))
        gradient = Image.new('L', (200, 600), 128)
        for y in range(600):
            value = round(255 * y / 599)
            gradient.paste(value, (0, y, 30, y + 1))
            gradient.paste(value, (170, y, 200, y + 1))
        self.assertIsNone(uniform_padding_color(gradient, (280, 600)))
        self.assertIsNone(uniform_padding_color(Image.new('L', canvas, 255), canvas))
        self.assertIsNone(uniform_padding_color(Image.new('L', (70, 100), 255), canvas,
                                                upscale=False))

    def test_a_small_page_is_padded_out_to_the_whole_canvas(self):
        # 891x1400 -> contain 1079x1696 -> padded to 1272x1696, as in the
        # shipped build where 174 of 187 images are exactly the canvas.
        out = resize_to_device(_page(891, 1400), KPW12, fill="white")
        self.assertEqual(out.size, KPW12)
        self.assertEqual(out.convert("RGB").getpixel((0, 848)), (255, 255, 255))

    def test_padding_uses_the_detected_fill_colour(self):
        out = resize_to_device(_page(891, 1400), KPW12, fill="black")
        self.assertEqual(out.convert("RGB").getpixel((0, 848)), (0, 0, 0))

    def test_automatic_solid_dark_fields_preserve_their_rgb_tint(self):
        page = Image.new("RGB", (100, 200), (26, 16, 4))
        page.paste((180, 90, 50), (10, 10, 90, 190))
        page.paste((18, 28, 12), (96, 0, 100, 200))
        for automatic in (False, True):
            out = resize_to_device(page, (140, 200), fill="black", edge_padding=automatic)
            for x, color in ((0, (26, 16, 4)), (139, (18, 28, 12))):
                self.assertEqual(out.getpixel((x, 100)), color if automatic else (0, 0, 0))
            self.assertEqual(out.crop((20, 0, 120, 200)).tobytes(), page.tobytes())

    def test_varying_dark_artwork_does_not_supply_a_solid_padding_tint(self):
        page = Image.new("RGB", (100, 200), (26, 16, 4))
        for y in range(0, 200, 10):
            page.paste((60, 50, 40), (0, y, 100, y + 5))
        out = resize_to_device(page, (140, 200), fill="black", edge_padding=True)
        self.assertEqual(out.getpixel((0, 100)), (0, 0, 0))
        self.assertEqual(out.getpixel((139, 100)), (0, 0, 0))

    @staticmethod
    def _color_page_with_interrupted_dark_background():
        page = Image.new("RGB", (100, 200), (24, 20, 19))
        page.paste((180, 35, 25), (10, 15, 90, 190))
        for y in (40, 120):
            page.paste((180, 180, 140), (0, y, 100, y + 15))
        return page

    def test_shared_color_background_survives_artwork_at_the_edges(self):
        page = self._color_page_with_interrupted_dark_background()
        self.assertEqual(detect_fill(page), "black")
        out = resize_to_device(page, (140, 200), fill="white", edge_padding=True)
        for x0 in (0, 120):
            self.assertEqual(out.crop((x0, 0, x0 + 20, 200)).getextrema(),
                             ((24, 24), (20, 20), (19, 19)))
        self.assertEqual(out.crop((20, 0, 120, 200)).tobytes(), page.tobytes())
        for fill in ("white", "black"):
            self.assertEqual(detect_fill(page, explicit=fill), fill)
            explicit = resize_to_device(page, (140, 200), fill=fill, edge_padding=False)
            self.assertEqual(explicit.crop((0, 0, 20, 200)).tobytes(),
                             Image.new("RGB", (20, 200), fill).tobytes())

    def test_shared_dark_background_does_not_override_white_paper_edge(self):
        page = self._color_page_with_interrupted_dark_background()
        page.paste("white", (0, 195, 100, 200))
        self.assertEqual(detect_fill(page), "white")
        out = resize_to_device(page, (140, 200), fill=detect_fill(page), edge_padding=True)
        self.assertEqual(out.getpixel((0, 100)), (255,) * 3)

    def test_two_dark_sides_alone_do_not_override_the_global_white_vote(self):
        page = self._color_page_with_interrupted_dark_background()
        page.paste((180, 35, 25), (0, 0, 100, 5))
        page.paste((180, 35, 25), (0, 195, 100, 200))
        out = resize_to_device(page, (140, 200), fill="white", edge_padding=True)
        self.assertEqual(out.getpixel((0, 100)), (255,) * 3)

    def test_a_light_edged_page_does_not_extend_its_black_top_field_sideways(self):
        # Kemono Jihen v1 ch2 p41 keeps a narrow black remnant at the top after
        # crop, but both full-height sides are predominantly white paper.
        page = Image.new("RGB", (100, 200), "white")
        page.paste("black", (0, 0, 100, 60))
        for y in range(page.height):
            value = 30 + round(225 * y / (page.height - 1))
            page.paste((value, value, value), (90, y, 100, y + 1))

        out = resize_to_device(
            page, (140, 200), fill="black", edge_padding=True,
        )

        self.assertEqual(out.getpixel((0, 10)), (255, 255, 255))
        self.assertEqual(out.getpixel((139, 10)), (255, 255, 255))
        self.assertEqual(out.getpixel((20, 10)), (0, 0, 0))

    def test_opposite_ends_of_a_gradient_get_independent_padding_colours(self):
        # Kemono Jihen v1 ch2 p22 has a black top-left field and a white
        # top-right gradient corner.  The page stays geometrically centred,
        # while the extensions continue those two ends without a colour seam.
        page = Image.new("RGB", (100, 200), "black")
        for x in range(page.width):
            value = round(255 * x / (page.width - 1))
            page.paste((value, value, value), (x, 0, x + 1, 30))
        for y in range(page.height):
            value = round(255 * (page.height - 1 - y) / (page.height - 1))
            page.paste((value, value, value), (90, y, 100, y + 1))

        out = resize_to_device(
            page, (140, 200), fill="black", edge_padding=True,
        )

        self.assertEqual(out.getpixel((0, 10)), (0, 0, 0))
        self.assertGreaterEqual(out.getpixel((139, 10))[0], 235)
        self.assertLessEqual(out.getpixel((139, 190))[0], 20)
        # Equal 20 px extensions mean the source itself remains centred.
        self.assertEqual(out.crop((20, 0, 120, 200)).tobytes(), page.tobytes())

    def test_white_frames_on_black_do_not_masquerade_as_a_gradient_field(self):
        # Kemono Jihen v1 ch2 p39: the page background is black and only its
        # frames are white. A white frame occupying one corner must not turn
        # the corresponding added side field white.
        page = Image.new("RGB", (100, 200), "black")
        page.paste("white", (0, 120, 55, 200))

        out = resize_to_device(
            page, (140, 200), fill="black", edge_padding=True,
        )

        self.assertEqual(out.getpixel((0, 150)), (0, 0, 0))
        self.assertEqual(out.getpixel((139, 150)), (0, 0, 0))

    def test_a_continuous_gradient_crossing_a_frame_is_still_a_page_field(self):
        page = Image.new("L", (200, 600), 128)
        for y in range(600):
            value = round(255 * y / 599)
            page.paste(value, (0, y, 30, y + 1))
            page.paste(value, (170, y, 200, y + 1))
        page.paste(0, (0, 300, 200, 301))
        depths = _padding_gradient_side_depths(page)
        self.assertGreater(depths["left"], 0)
        self.assertGreater(depths["right"], 0)

    def test_curved_grey_gradients_are_not_rejected_at_a_frame(self):
        import numpy as np

        for steepness in (2, 4, 8):
            for noise in (2, 8, 20):
                with self.subTest(steepness=steepness, noise=noise):
                    rng = np.random.default_rng(5)
                    pixels = np.full((600, 400, 3), (200, 30, 30), dtype=np.uint8)
                    tone = 154 / (1 + np.exp(-(np.arange(600) - 360) / steepness))
                    for x in (0, 360):
                        field = np.clip(tone[:, None] + rng.integers(-noise, noise + 1, (600, 40)), 0, 255)
                        pixels[:, x:x + 40] = field[:, :, None]
                    pixels[360:362] = 0
                    page = Image.fromarray(pixels)
                    out = resize_to_device(page, (500, 600), fill="black", edge_padding=True)
                    for x in (0, 490):
                        tail = np.asarray(out.crop((x, 550, x + 10, 600)))
                        self.assertGreater(float(tail.mean()), 130)
                        self.assertLess(float(tail.mean()), 170)

    def test_no_padding_keeps_the_page_proportions(self):
        out = resize_to_device(_page(891, 1400), KPW12, no_padding=True)
        self.assertEqual(out.size, (1079, 1696))

    def test_hard_background_change_keeps_pure_fields_and_each_side_boundary(self):
        for mode in ("RGB", "L"):
            for reverse in (False, True):
                with self.subTest(mode=mode, reverse=reverse):
                    top, bottom = ("white", "black") if reverse else ("black", "white")
                    page = Image.new(mode, (100, 200), top)
                    page.paste(bottom, (0, 110, 100, 200))
                    page.paste(top, (95, 110, 100, 112))
                    # Full-bleed artwork below the transition on one side.
                    page.paste(128 if mode == "L" else (128,) * 3, (0, 150, 65, 200))
                    out = resize_to_device(page, (140, 200), fill=top, edge_padding=True)
                    for x0, x1, split in ((0, 20, 110), (120, 140, 112)):
                        for y0, y1, color in ((0, split, top), (split, 200, bottom)):
                            self.assertEqual(
                                out.crop((x0, y0, x1, y1)).tobytes(),
                                Image.new(mode, (x1 - x0, y1 - y0), color).tobytes(),
                            )
                    self.assertEqual(out.crop((20, 0, 120, 200)).tobytes(), page.tobytes())

    def test_hard_background_change_respects_explicit_solid_padding(self):
        page = Image.new("RGB", (100, 200), "black")
        page.paste("white", (0, 110, 100, 200))
        for fill in ("white", "black"):
            out = resize_to_device(page, (140, 200), fill=fill, edge_padding=False)
            self.assertEqual(out.crop((0, 0, 20, 200)).tobytes(),
                             Image.new("RGB", (20, 200), fill).tobytes())

    def test_sharp_prefix_alignment_preserves_paper_and_slanted_transitions(self):
        from maic._image_pipeline import _align_horizontal_dark_prefix

        for kind in ("paper", "slanted"):
            with self.subTest(kind=kind):
                page = Image.new("L", (200, 400), 1)
                for x in range(40):
                    split = 200 if kind == "paper" else 200 + x
                    page.paste(255 if kind == "paper" else 180, (x, split, x + 1, 400))
                extension = Image.new("L", (20, 400), 180)
                extension.paste(1, (0, 0, 20, 200))
                result = _align_horizontal_dark_prefix(page, "left", 40, extension)
                self.assertEqual(result.tobytes(), extension.tobytes())

    def test_compound_field_preserves_a_shallow_diagonal_transition(self):
        import numpy as np

        width, height, depth = 640, 800, 128
        rng = np.random.default_rng(29)
        pixels = np.full((height, width), 90, dtype=np.uint8)
        yy, xx = np.mgrid[:height, :depth]
        for side in ("left", "right"):
            base = 300 if side == "left" else 300 - 0.1 * (depth - 1)
            front = base + 0.1 * xx
            tone = 210 - 80 * np.maximum(0, yy - front) / (height - front)
            field = np.where(yy < front, 1, np.clip(tone + rng.normal(0, 30, (height, depth)), 0, 255))
            if side == "left":
                pixels[:, :depth] = field
            else:
                pixels[:, -depth:] = field
        page = Image.fromarray(pixels)
        out = resize_to_device(page, (740, 800), fill="black", edge_padding=True)
        rendered = np.asarray(out)
        for start in (0, 690):
            front = np.argmax(rendered[:, start:start + 50] > 24, axis=0)
            self.assertGreaterEqual(int(front[-1]) - int(front[0]), 3)
            self.assertLessEqual(int(front[-1]) - int(front[0]), 8)
        self.assertEqual(out.crop((50, 0, 690, 800)).tobytes(), page.tobytes())

    def test_manual_crop_keeps_the_coloured_texture_next_to_the_new_edge(self):
        import numpy as np

        width, height = 600, 1200
        yy, xx = np.mgrid[:height, :width]
        progress = np.clip((yy - 500) / 200 + 0.5, 0, 1)
        gray = np.where(((xx + yy) % 5) / 5 < progress, 100, 230).astype(np.uint8)
        blue = np.clip(100 + xx * 0.5, 0, 255).astype(np.uint8)
        pixels = np.stack((gray, gray, blue), axis=2)
        pixels[:, 120:] = (180, 50, 50)
        original = Image.fromarray(pixels)
        for removed in (0, 3, 5, 8, 20, 90):
            for mirror in (False, True):
                with self.subTest(removed=removed, mirror=mirror):
                    source = original.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if mirror else original.copy()
                    box = (0, 0, width - removed, height) if mirror else (removed, 0, width, height)
                    source.info["maic_crop_reference_box"] = box
                    cropped = source.crop(box)
                    out = resize_to_device(cropped, (800, height), fill="black", edge_padding=True,
                                           background_source=source)
                    rendered = np.asarray(out)
                    offset = (out.width - cropped.width) // 2
                    edge = offset + cropped.width if mirror else offset - 1
                    columns = edge + np.arange(30) if mirror else edge - np.arange(30)
                    blue_means = rendered[420:580, columns, 2].mean(axis=0)
                    expected = 100 + 0.5 * (removed - np.arange(30))
                    self.assertTrue(np.all(np.abs(blue_means - expected) <= 1))
                    self.assertEqual(out.crop((offset, 0, offset + cropped.width, height)).tobytes(), cropped.tobytes())

    def test_a_local_panel_gap_does_not_confirm_a_shared_page_field(self):
        page = Image.new("L", (100, 400), 0)
        page.paste(255, (0, 260, 100, 400))
        page.paste(255, (0, 250, 40, 260))
        page.paste(255, (60, 250, 94, 260))
        page.paste(128, (0, 310, 40, 400))
        # This apparent separator ends inside the drawing, so it cannot
        # establish the page background's height at the outside margins.
        page.paste(128, (40, 330, 60, 400))
        out = resize_to_device(page, (140, 400), fill="black", edge_padding=True)
        for x0 in (0, 120):
            self.assertEqual(out.crop((x0, 0, x0 + 20, 400)).getextrema(), (0, 0))

    def test_paired_field_boundary_survives_artwork_at_both_page_ends(self):
        for mode in ("RGB", "L"):
            for reverse in (False, True):
                for mirror in (False, True):
                    with self.subTest(mode=mode, reverse=reverse, mirror=mirror):
                        page = Image.new(mode, (100, 400), "white")
                        page.paste("black", (0, 230, 100, 400))
                        page.paste(128 if mode == "L" else (128,) * 3, (85, 0, 100, 120))
                        page.paste(128 if mode == "L" else (128,) * 3, (0, 310, 40, 400))
                        page.paste("white", (12, 250, 88, 300))
                        if reverse:
                            page = page.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                        if mirror:
                            page = page.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                        out = resize_to_device(page, (140, 400), fill="black", edge_padding=True)
                        split = 170 if reverse else 230
                        top, bottom = ("black", "white") if reverse else ("white", "black")
                        for x0 in (0, 120):
                            for y0, y1, color in ((0, split, top), (split, 400, bottom)):
                                self.assertEqual(out.crop((x0, y0, x0 + 20, y1)).tobytes(),
                                                 Image.new(mode, (20, y1 - y0), color).tobytes())
                        self.assertEqual(out.crop((20, 0, 120, 400)).tobytes(), page.tobytes())

    def test_disconnected_edge_fragments_do_not_establish_an_interrupted_field(self):
        from maic._image_pipeline import _hard_field_side_transitions

        page = Image.new("L", (100, 400), 128)
        for x0 in (0, 90):
            page.paste(255, (x0, 0, x0 + 10, 230))
            page.paste(0, (x0, 230, x0 + 10, 310))
        self.assertIsNone(_hard_field_side_transitions(page))

    def test_internal_gutter_confirms_one_field_height_beside_earlier_panels(self):
        # The lower panels start before the page field ends. The internal
        # separator and clean outside field establish one shared boundary.
        for mode in ("RGB", "L"):
            for reverse in (False, True):
                for mirror in (False, True):
                    with self.subTest(mode=mode, reverse=reverse, mirror=mirror):
                        top, bottom = ("white", "black") if reverse else ("black", "white")
                        page = Image.new(mode, (100, 400), top)
                        page.paste(bottom, (0, 260, 100, 400))
                        page.paste(bottom, (0, 250, 40, 260))
                        page.paste(bottom, (60, 250, 94, 260))
                        page.paste(128 if mode == "L" else (128,) * 3, (0, 310, 40, 400))
                        if mirror:
                            page = page.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                        out = resize_to_device(page, (140, 400), fill=top, edge_padding=True)
                        split = 260
                        for x0 in (0, 120):
                            for y0, y1, color in ((0, split, top), (split, 400, bottom)):
                                self.assertEqual(out.crop((x0, y0, x0 + 20, y1)).tobytes(),
                                                 Image.new(mode, (20, y1 - y0), color).tobytes())
                        self.assertEqual(out.crop((20, 0, 120, 400)).tobytes(), page.tobytes())

    def test_full_bleed_side_inherits_the_clean_field_boundary(self):
        for reverse in (False, True):
            for mirror in (False, True):
                with self.subTest(reverse=reverse, mirror=mirror):
                    top, bottom = ("white", "black") if reverse else ("black", "white")
                    page = Image.new("RGB", (100, 200), top)
                    page.paste((128,) * 3, (0, 0, 90, 96))
                    page.paste(bottom, (0, 100, 100, 200))
                    page.paste(top, (95, 100, 100, 103))
                    if mirror:
                        page = page.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                    out = resize_to_device(page, (140, 200), fill=top, edge_padding=True)
                    split = 103
                    for x0 in (0, 120):
                        for y0, y1, color in ((0, split, top), (split, 200, bottom)):
                            self.assertEqual(
                                out.crop((x0, y0, x0 + 20, y1)).tobytes(),
                                Image.new("RGB", (20, y1 - y0), color).tobytes(),
                            )
                    self.assertEqual(out.crop((20, 0, 120, 200)).tobytes(), page.tobytes())

    def test_hard_field_padding_matches_the_source_black_tone(self):
        for mode, dark in (("RGB", (5, 7, 9)), ("L", 6)):
            for reverse in (False, True):
                with self.subTest(mode=mode, reverse=reverse):
                    top, bottom = ("white", dark) if reverse else (dark, "white")
                    page = Image.new(mode, (100, 200), top)
                    page.paste(bottom, (0, 110, 100, 200))
                    out = resize_to_device(page, (140, 200), fill="black", edge_padding=True)
                    for x0 in (0, 120):
                        for y0, y1, color in ((0, 110, top), (110, 200, bottom)):
                            self.assertEqual(
                                out.crop((x0, y0, x0 + 20, y1)).tobytes(),
                                Image.new(mode, (20, y1 - y0), color).tobytes(),
                            )
                    self.assertEqual(out.crop((20, 0, 120, 200)).tobytes(), page.tobytes())

    def test_short_edge_line_without_spanning_gutter_does_not_change_fields(self):
        page = Image.new("RGB", (100, 200), "black")
        page.paste((128,) * 3, (0, 0, 90, 96))
        page.paste("white", (0, 100, 100, 200))
        # Both edge profiles look like a field change, but the short black
        # line does not connect across the page, so it is not a page gutter.
        page.paste((128,) * 3, (10, 96, 90, 100))
        page.paste("black", (95, 100, 100, 103))
        out = resize_to_device(page, (140, 200), fill="black", edge_padding=True)
        for x0 in (0, 120):
            self.assertEqual(out.crop((x0, 0, x0 + 20, 200)).getextrema(), ((0, 0),) * 3)

    def test_hard_field_padding_keeps_the_resized_gray_transition(self):
        from PIL import ImageOps

        page = Image.new("RGB", (100, 200), (6,) * 3)
        page.paste("white", (0, 100, 100, 200))
        page.paste((150,) * 3, (0, 100, 100, 101))
        page.paste((237,) * 3, (0, 101, 100, 102))
        for mode in ("RGB", "L"):
            for top_white in (False, True):
                source = page.convert(mode)
                if top_white:
                    source = source.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                for canvas in ((70, 100), (140, 200), (280, 400)):
                    with self.subTest(mode=mode, top_white=top_white, canvas=canvas):
                        method = Image.Resampling.LANCZOS if canvas[1] < source.height else Image.Resampling.BICUBIC
                        fitted = ImageOps.contain(source, canvas, method=method)
                        gray = fitted.convert("L")
                        out = resize_to_device(source, canvas, fill="black", edge_padding=True)
                        offset = (out.width - fitted.width) // 2
                        dark = (6,) * 3 if mode == "RGB" else 6
                        for x0, x1 in ((0, offset), (offset + fitted.width, out.width)):
                            for y in range(out.height):
                                value = gray.getpixel((0, y))
                                if value >= 252:
                                    # Suppress isolated near-white Lanczos ringing.
                                    self.assertGreaterEqual(out.convert("L").getpixel((x0, y)), 252)
                                    continue
                                color = (dark if value <= 24 else "white" if value >= 254
                                         else fitted.getpixel((0, y)))
                                self.assertEqual(
                                    out.crop((x0, y, x1, y + 1)).tobytes(),
                                    Image.new(mode, (x1 - x0, 1), color).tobytes(),
                                )
                        self.assertEqual(out.crop((offset, 0, offset + fitted.width, out.height)).tobytes(),
                                         fitted.tobytes())

    def test_faint_scan_fringe_is_removed_only_from_blank_white_field(self):
        for mirror in (False, True):
            page = Image.new("RGB", (100, 200), (6,) * 3)
            page.paste("white", (0, 110, 100, 200))
            page.paste((250,) * 3, (99, 110, 100, 200))
            if mirror:
                page = page.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            original = page.tobytes()
            out = resize_to_device(page, (140, 200), fill="black", edge_padding=True)
            expected = page.copy()
            expected.paste("white", (0, 110, 1, 200) if mirror else (99, 110, 100, 200))
            self.assertEqual(out.crop((20, 0, 120, 200)).tobytes(), expected.tobytes())
            self.assertEqual(page.tobytes(), original)

    def test_scan_fringe_cleanup_preserves_nonblank_or_tinted_field(self):
        for interior in ("artwork", "tint"):
            page = Image.new("RGB", (100, 200), (6,) * 3)
            page.paste("white", (0, 110, 100, 200))
            page.paste((250,) * 3, (99, 110, 100, 200))
            if interior == "artwork":
                page.paste("black", (96, 140, 98, 160))
            else:
                page.paste((250,) * 3, (96, 110, 98, 200))
            out = resize_to_device(page, (140, 200), fill="black", edge_padding=True)
            self.assertEqual(out.crop((20, 0, 120, 200)).tobytes(), page.tobytes())

    def test_unrelated_side_boundaries_do_not_create_a_background_change(self):
        page = Image.new("RGB", (100, 200), "black")
        page.paste("white", (0, 110, 40, 200))
        page.paste("white", (60, 140, 100, 200))
        out = resize_to_device(page, (140, 200), fill="black", edge_padding=True)
        self.assertEqual(out.crop((0, 0, 20, 200)).getextrema(), ((0, 0),) * 3)
        self.assertEqual(out.crop((120, 0, 140, 200)).getextrema(), ((0, 0),) * 3)

    @staticmethod
    def _tinted_page(tint, artwork=(220, 40, 40)):
        """A colour page whose own background runs off every edge."""
        page = Image.new("RGB", (100, 200), tint)
        page.paste(artwork, (20, 30, 80, 170))
        return page

    def test_a_tinted_page_background_is_carried_into_the_padding(self):
        # Gachiakuta v5 ch37 p1 is drawn on yellow and v6 ch46 p1 on grey
        # concrete; both bleed off all four edges. Paper bars beside them read
        # as a defect, the way a black bar does beside a dark page.
        for tint in ((200, 200, 200), (255, 210, 0)):
            with self.subTest(tint=tint):
                page = self._tinted_page(tint)
                out = resize_to_device(
                    page, (140, 200), fill=detect_fill(page), edge_padding=True
                )
                expected = tuple((value, value) for value in tint)
                self.assertEqual(out.crop((0, 0, 20, 200)).getextrema(), expected)
                self.assertEqual(out.crop((120, 0, 140, 200)).getextrema(), expected)
                self.assertEqual(out.crop((20, 0, 120, 200)).tobytes(), page.tobytes())

    @staticmethod
    def _interrupted_tint_page():
        """A tinted page whose own edges are broken up by display artwork.

        Gachiakuta v8 ch64 p1 runs its title lettering down both sides in
        white and fills the foot of the page with the character, so the grey
        it is drawn on holds well under half of any one edge -- yet both side
        medians land on it exactly, and nothing else on those edges is more
        common.
        """
        page = Image.new("RGB", (100, 200), (170, 170, 170))
        page.paste((252, 252, 252), (25, 0, 75, 120))
        page.paste((252, 252, 252), (0, 40, 14, 110))
        page.paste((252, 252, 252), (86, 40, 100, 110))
        page.paste((30, 30, 30), (0, 150, 100, 200))
        page.paste((200, 40, 40), (20, 124, 80, 146))
        return page

    def test_a_tint_broken_up_by_artwork_is_still_the_page_background(self):
        page = self._interrupted_tint_page()
        out = resize_to_device(
            page, (140, 200), fill=detect_fill(page), edge_padding=True
        )
        expected = ((170, 170), (170, 170), (170, 170))
        self.assertEqual(out.crop((0, 0, 20, 200)).getextrema(), expected)
        self.assertEqual(out.crop((120, 0, 140, 200)).getextrema(), expected)

    def test_a_tint_the_edges_do_not_agree_on_is_not_the_background(self):
        # Take the grey off one side and the two medians no longer meet, so
        # there is no shared field to carry outwards.
        page = self._interrupted_tint_page()
        page.paste((120, 90, 60), (0, 0, 8, 40))
        page.paste((120, 90, 60), (0, 110, 8, 150))
        out = resize_to_device(
            page, (140, 200), fill=detect_fill(page), edge_padding=True
        )
        self.assertNotEqual(
            out.crop((0, 0, 20, 200)).getextrema(),
            ((170, 170), (170, 170), (170, 170)),
        )

    def test_a_near_white_page_still_pads_with_paper(self):
        # Paper is never quite 255. A page that is merely off-white is still
        # a white page, and padding it with its own grey would show a seam.
        page = self._tinted_page((250, 249, 248))
        out = resize_to_device(
            page, (140, 200), fill=detect_fill(page), edge_padding=True
        )
        self.assertEqual(out.crop((0, 0, 20, 200)).getextrema(), ((255, 255),) * 3)

    def test_a_tint_down_one_side_is_not_the_page_background(self):
        page = Image.new("RGB", (100, 200), "white")
        page.paste((220, 40, 40), (0, 0, 10, 200))
        out = resize_to_device(
            page, (140, 200), fill=detect_fill(page), edge_padding=True
        )
        self.assertEqual(out.crop((120, 0, 140, 200)).getextrema(), ((255, 255),) * 3)

    @staticmethod
    def _color_page_with_textured_gray_field():
        # Jigokuraku v2 ch7 p2: red artwork reaches the left edge, while
        # the right carries a full-height, slightly mottled grey field.
        page = Image.new("RGB", (200, 300), (180, 0, 40))
        page.paste((210, 205, 200), (0, 210, 175, 300))
        for y in range(page.height):
            for x in range(194, 200):
                level = 60 + ((x * 7 + y * 3) % 21) - 10
                page.putpixel((x, y), (level, level - 1, level + 5))
        return page

    def test_textured_gray_field_supplies_padding_despite_opposite_artwork(self):
        import numpy as np

        page = self._color_page_with_textured_gray_field()
        out = resize_to_device(page, (240, 300), fill=detect_fill(page), edge_padding=True)
        for box in ((0, 0, 20, 300), (220, 0, 240, 300)):
            values = np.asarray(out.crop(box), dtype=float)
            self.assertTrue(np.all(np.abs(np.mean(values, axis=(0, 1)) - (60, 59, 65)) < 2))
            self.assertGreater(float(np.std(values[:, :, 0])), 3)
            self.assertTrue(np.all(np.abs(values - (60, 59, 65)) <= 10))
        self.assertEqual(out.crop((20, 0, 220, 300)).tobytes(), page.tobytes())

    def test_gray_texture_continues_the_source_edge_at_the_seam(self):
        page = self._color_page_with_textured_gray_field()
        out = resize_to_device(page, (240, 300), fill="black", edge_padding=True)
        self.assertEqual(out.crop((220, 0, 221, 300)).tobytes(),
                         page.crop((199, 0, 200, 300)).tobytes())

    def test_gray_texture_is_reproducible(self):
        page = self._color_page_with_textured_gray_field()
        first = resize_to_device(page, (240, 300), fill="black", edge_padding=True)
        second = resize_to_device(page, (240, 300), fill="black", edge_padding=True)
        self.assertEqual(first.tobytes(), second.tobytes())

    def test_stray_ink_in_gray_field_is_not_copied_into_padding(self):
        page = self._color_page_with_textured_gray_field()
        page.paste("black", (196, 120, 200, 123))
        out = resize_to_device(page, (240, 300), fill="black", edge_padding=True)
        for box in ((0, 0, 20, 300), (220, 0, 240, 300)):
            self.assertGreater(out.crop(box).convert("L").getextrema()[0], 40)
        self.assertEqual(out.crop((20, 0, 220, 300)).tobytes(), page.tobytes())

    def test_textured_gray_field_respects_explicit_border_color(self):
        page = self._color_page_with_textured_gray_field()
        for color in ("black", "white"):
            out = resize_to_device(page, (240, 300), fill=color, edge_padding=False)
            self.assertEqual(out.crop((0, 0, 20, 300)).tobytes(),
                             Image.new("RGB", (20, 300), color).tobytes())

    def test_very_dark_textured_field_is_preserved_in_color_and_grayscale(self):
        import numpy as np

        page = Image.new("RGB", (200, 300), (13, 11, 19))
        page.paste((180, 30, 30), (20, 10, 200, 290))
        for y in range(300):
            for x in range(8):
                noise = (x * 7 + y * 3) % 15 - 7
                page.putpixel((x, y), (13 + noise, 11 + noise, 19 + noise))
        for mode in ("RGB", "L"):
            with self.subTest(mode=mode):
                source = page.convert(mode)
                out = resize_to_device(source, (240, 300), fill=detect_fill(source), edge_padding=True)
                for box in ((0, 0, 20, 300), (220, 0, 240, 300)):
                    field = out.crop(box).convert("RGB")
                    values = np.asarray(field, dtype=float)
                    expected = (13, 11, 19) if mode == "RGB" else (12, 12, 12)
                    self.assertTrue(np.all(abs(values.mean((0, 1)) - expected) < 2))
                    self.assertGreater(float(values.std((0, 1)).min()), 2)
                self.assertEqual(out.crop((20, 0, 220, 300)).tobytes(), source.tobytes())
        explicit = resize_to_device(page, (240, 300), fill="black", edge_padding=False)
        self.assertEqual(explicit.crop((0, 0, 20, 300)).getextrema(), ((0, 0),) * 3)

    def test_dark_field_can_be_established_by_top_and_bottom_texture(self):
        import numpy as np

        page = Image.new("RGB", (200, 300), (13, 11, 19))
        page.paste((180, 80, 50), (8, 10, 192, 290))
        for y in range(300):
            for x in range(200):
                if x < 4:
                    noise = (x * 7 + y * 3) % 7
                    page.putpixel((x, y), (noise, noise, noise + 1))
                elif x >= 196:
                    noise = (x * 7 + y * 3) % 7
                    page.putpixel((x, y), (4 + noise, 3 + noise, 8 + noise))
                if y < 4 or y >= 296:
                    noise = (x * 7 + y * 3) % 13 - 6
                    base = (23, 18, 25) if y < 4 else (40, 35, 46)
                    page.putpixel((x, y), tuple(v + noise for v in base))
        for mode in ("RGB", "L"):
            source = page.convert(mode)
            out = resize_to_device(source, (240, 300), fill="black", edge_padding=True)
            for box in ((0, 0, 20, 300), (220, 0, 240, 300)):
                pixels = np.asarray(out.crop(box).convert("RGB"), dtype=float)
                self.assertGreater(float(pixels.mean()), 4)
                self.assertGreater(float(pixels.std()), 2)
                self.assertLess(float(pixels.max()), 65)
            self.assertEqual(out.crop((20, 0, 220, 300)).tobytes(), source.tobytes())

    def test_interrupted_dark_field_does_not_extend_bright_artwork(self):
        import numpy as np

        page = Image.new("RGB", (200, 300))
        for y in range(300):
            for x in range(200):
                noise = (x * 7 + y * 3) % 16
                page.putpixel((x, y), (noise, noise // 2, noise // 2 + 1))
        page.paste((220, 160, 150), (10, 30, 190, 270))
        page.paste((240, 20, 80), (0, 225, 10, 300))
        page.paste((240, 20, 80), (190, 0, 200, 75))
        out = resize_to_device(page, (240, 300), fill="black", edge_padding=True)
        for box in ((0, 0, 20, 300), (220, 0, 240, 300)):
            pixels = np.asarray(out.crop(box), dtype=float)
            self.assertGreater(float(pixels.mean()), 1)
            self.assertGreater(float(pixels.std()), 2)
            self.assertLess(float(pixels.max()), 50)
        self.assertEqual(out.crop((20, 0, 220, 300)).tobytes(), page.tobytes())

    def test_thin_gray_frame_cannot_supply_the_page_background(self):
        page = self._color_page_with_textured_gray_field()
        page.paste((180, 0, 40), (194, 0, 199, 300))
        out = resize_to_device(page, (240, 300), fill="black", edge_padding=True)
        self.assertEqual(out.getpixel((0, 150)), (0, 0, 0))

    def test_gray_artwork_fragment_cannot_supply_the_page_background(self):
        page = self._color_page_with_textured_gray_field()
        page.paste((180, 0, 40), (194, 0, 200, 50))
        out = resize_to_device(page, (240, 300), fill="black", edge_padding=True)
        self.assertEqual(out.getpixel((0, 150)), (0, 0, 0))

    def test_different_gray_fields_do_not_choose_one_global_padding_shade(self):
        page = self._color_page_with_textured_gray_field()
        page.paste((120, 120, 125), (0, 0, 6, 300))
        out = resize_to_device(page, (240, 300), fill="black", edge_padding=True)
        self.assertEqual(out.getpixel((0, 150)), (0, 0, 0))

    def test_gray_gradient_does_not_supply_a_solid_background_shade(self):
        page = self._color_page_with_textured_gray_field()
        for y in range(page.height):
            level = 40 + y * 120 // page.height
            page.paste((level, level, level), (194, y, 200, y + 1))
        from maic._image_pipeline import _shared_page_background
        self.assertIsNone(_shared_page_background(page))

    def test_broad_tone_reversals_are_not_a_gradient_but_a_smooth_field_is(self):
        import numpy as np
        from maic._image_pipeline import has_gradient_background

        for mode in ("L", "RGB"):
            for mirrored in (False, True):
                for irregular in (False, True):
                    with self.subTest(mode=mode, mirrored=mirrored, irregular=irregular):
                        pixels = np.full((600, 400), 60, dtype=np.uint8)
                        tone = np.interp(np.arange(600), (0, 70, 120, 220, 599),
                                         (100, 230, 170 if irregular else 245, 255, 255))
                        pixels[:, :40] = np.rint(tone[:, None]).astype(np.uint8)
                        if mode == "RGB":
                            tinted = np.maximum(pixels.astype(np.int16) - 20, 0).astype(np.uint8)
                            pixels = np.stack((tinted, pixels, tinted), axis=2)
                        page = Image.fromarray(pixels)
                        if mirrored:
                            page = page.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                        self.assertEqual(has_gradient_background(page), not irregular)

    def test_light_gray_and_colored_fields_with_outlines_are_not_gradient_backgrounds(self):
        from PIL import ImageDraw, ImageOps
        from maic._image_pipeline import _gradient_color_axis

        for mode in ("L", "RGB"):
            for side in ("left", "right"):
                with self.subTest(mode=mode, side=side):
                    page = Image.new(mode, (200, 400), "white")
                    for y in range(400):
                        value = round(255 - 55 * y / 399)
                        color = value if mode == "L" else (value - 45, value, value - 45)
                        for x0 in (0, 168):
                            page.paste(color, (x0, y, x0 + 32, y + 1))
                    self.assertIsNotNone(_gradient_color_axis(page, side))
                    for ink in (0, 64, 80):
                        with self.subTest(ink=ink):
                            drawing = page.copy()
                            ImageDraw.Draw(drawing).line((0, 180, 90, 280), fill=ink if mode == "L" else (ink,) * 3)
                            if side == "right":
                                drawing = ImageOps.mirror(drawing)
                            self.assertIsNone(_gradient_color_axis(drawing, side))

    def test_completed_paper_gradient_does_not_copy_later_edge_artwork(self):
        from PIL import ImageDraw
        from unittest.mock import patch

        clean = Image.new("L", (140, 600), 255)
        for y in range(300):
            for x in range(140):
                fraction = max(0, min(1, (y - 100 - 0.4 * x) / 100))
                clean.putpixel((x, y), 255 if ((x + y) % 5) / 5 < fraction else 0)
        for side in ("left", "right"):
            for mode in ("L", "RGB"):
                for forward in (False, True):
                    with self.subTest(side=side, mode=mode, forward=forward):
                        source = clean.convert(mode)
                        drawing = source.copy()
                        ImageDraw.Draw(drawing).ellipse((-20, 430, 160, 520), fill=160 if mode == "L" else (160,) * 3)
                        before = drawing.tobytes()
                        def extend():
                            return _gradient_side_extension(drawing, side, 32, (24, 600), mode,
                                                            clean_profile=True, preserve_texture_direction=forward)
                        with patch('maic._image_pipeline._completed_gradient_paper_tail', return_value=None):
                            previous = extend()
                        extension = extend()
                        self.assertEqual(previous.crop((0, 0, 24, 180)).tobytes(),
                                         extension.crop((0, 0, 24, 180)).tobytes())
                        self.assertEqual(extension.crop((0, 350, 24, 600)).convert("L").getextrema(), (255, 255))
                        self.assertEqual(drawing.tobytes(), before)

    def test_short_stipple_front_is_not_diluted_by_a_long_solid_gray_tail(self):
        from PIL import ImageChops, ImageFilter, ImageStat

        for side in ("left", "right"):
            with self.subTest(side=side):
                page = Image.new("L", (100, 600), 154)
                x0 = 0 if side == "left" else 76
                for y in range(600):
                    fraction = max(0, min(1, (y - 120) / 50))
                    for x in range(x0, x0 + 24):
                        selector = ((x * 1103515245 + y * 12345) & 0xFFFF) / 65535
                        page.putpixel((x, y), 154 if selector < fraction else 255)
                extension = _gradient_side_extension(
                    page, side, 24, (40, 600), "L",
                    clean_profile=True, slope_override=1,
                    preserve_texture_direction=True,
                )
                front = extension.crop((0, 125, 40, 165))
                detail = ImageChops.difference(front, front.filter(ImageFilter.GaussianBlur(1)))
                self.assertGreater(ImageStat.Stat(detail).mean[0], 10)
                self.assertGreater(ImageStat.Stat(front).stddev[0], 35)
                seam_x = 39 if side == "left" else 0
                source_x = 0 if side == "left" else 99
                self.assertEqual(extension.crop((seam_x, 125, seam_x + 1, 165)).tobytes(),
                                 page.crop((source_x, 125, source_x + 1, 165)).tobytes())

    def test_gray_stipple_keeps_both_diagonal_front_and_dot_direction(self):
        import numpy as np
        from PIL import ImageFilter

        page = Image.new("L", (100, 360), 154)
        for y in range(page.height):
            for x in range(page.width):
                fraction = max(0, min(1, (y - 120 - 0.8 * x) / 60 + 0.5))
                page.putpixel((x, y), 154 if ((x + y) % 4) / 4 < fraction else 255)

        def dot_direction(image, start, end):
            return sum(
                (image.getpixel((x, y)) == image.getpixel((x + 1, y + 1)))
                - (image.getpixel((x, y)) == image.getpixel((x + 1, y - 1)))
                for y in range(1, image.height - 1) for x in range(start, end - 1)
            )

        for side in ("left", "right"):
            with self.subTest(side=side):
                extension = _gradient_side_extension(
                    page, side, 32, (24, 360), "L",
                    clean_profile=True, preserve_texture_direction=True,
                )
                start, end = (0, 16) if side == "left" else (8, 24)
                smooth = np.asarray(extension.filter(ImageFilter.GaussianBlur(3)))
                crossings = [int(np.flatnonzero(smooth[:, x] <= 204)[0]) for x in range(start, end)]
                slope = float(np.polyfit(range(start, end), crossings, 1)[0])
                self.assertGreater(slope, 0.3)
                self.assertLess(slope, 1.3)
                self.assertGreater(dot_direction(page, 10, 30) * dot_direction(extension, start, end), 0)

    def test_gradient_texture_phase_is_anchored_to_page_not_padding_width(self):
        page = Image.new("L", (160, 420))
        for y in range(page.height):
            for x in range(page.width):
                fraction = max(0, min(1, (y - 150 - 0.6 * x) / 70 + 0.5))
                page.putpixel((x, y), 255 if ((x + y) % 5) / 5 < fraction else 0)
        for side in ("left", "right"):
            with self.subTest(side=side):
                small, large = [
                    _gradient_side_extension(page, side, 36, (width, 420), "L",
                                             clean_profile=True, preserve_texture_direction=True,
                                             analysis_image=page)
                    for width in (65, 85)
                ]
                start = 20 if side == "left" else 0
                self.assertEqual(large.crop((start, 0, start + 65, 420)).tobytes(), small.tobytes())

    def test_gradient_grain_does_not_repeat_in_whole_field_stripes(self):
        import numpy as np

        rng = np.random.default_rng(19)
        progress = np.clip((np.arange(420) - 110) / 200, 0, 1)
        pixels = np.where(rng.random((420, 100)) < progress[:, None], 255, 0).astype('uint8')
        page = Image.fromarray(pixels)
        for side in ("left", "right"):
            with self.subTest(side=side):
                extension = _gradient_side_extension(
                    page, side, 36, (140, 420), "L", clean_profile=True,
                    preserve_texture_direction=True, analysis_image=page,
                    slope_override=0,
                )
                grain = np.asarray(extension)[170:250, 12:128]
                # The old full-field copy repeated every 26 pixels. A repeat
                # remains obvious even when its overlapping join is softened.
                agreement = np.mean(grain[:, :-26] == grain[:, 26:])
                self.assertLess(agreement, 0.8)
                self.assertGreater(grain.std(), 90)

    def test_single_side_gradient_does_not_copy_inner_panel_rule_into_margin(self):
        page = Image.new("L", (200, 420), 0)
        for y in range(420):
            level = round(255 * max(0, min(1, (y - 230) / 120)))
            page.paste(level, (0, y, 40, y + 1))
        page.paste(0, (40, 0, 42, 420))
        page.paste(255, (42, 0, 190, 420))
        out = resize_to_device(page, (240, 420), fill="black", edge_padding=True)
        self.assertEqual(out.crop((0, 370, 20, 420)).getextrema(), (255, 255))
        self.assertEqual(out.crop((20, 0, 220, 420)).tobytes(), page.tobytes())

    def test_gradient_padding_preserves_rgb_endpoints_texture_and_direction(self):
        import numpy as np
        from PIL import ImageFilter

        colors = (
            ((245, 245, 245), (40, 170, 70)),
            ((245, 245, 245), (40, 85, 190)),
            ((210, 210, 210), (120, 120, 120)),
            # Equal luminance: green/blue still constitutes a real gradient.
            ((0, 50, 0), (0, 0, 255)),
        )
        for top, bottom in colors:
            for stipple in (False, True):
                with self.subTest(top=top, bottom=bottom, stipple=stipple):
                    page = Image.new("RGB", (160, 360), (200, 30, 30))
                    for y in range(360):
                        for x in list(range(32)) + list(range(128, 160)):
                            fraction = max(0, min(1, (y - 120 - 0.7 * x) / 70 + 0.5))
                            if stipple:
                                fraction = float(((x + y) % 4) / 4 < fraction)
                            color = tuple(round(a + fraction * (b - a)) for a, b in zip(top, bottom))
                            page.putpixel((x, y), color)
                    out = resize_to_device(page, (200, 360), fill="white", edge_padding=True,
                                           background_hint=bottom)
                    automatic = resize_to_device(page, (200, 360), fill="white", edge_padding=True)
                    self.assertEqual(automatic.tobytes(), out.tobytes())
                    self.assertEqual(out.crop((20, 0, 180, 360)).tobytes(), page.tobytes())
                    for box in ((0, 0, 20, 360), (180, 0, 200, 360)):
                        extension = out.crop(box)
                        self.assertEqual(extension.getpixel((10, 0)), top)
                        self.assertEqual(extension.getpixel((10, 359)), bottom)
                        rgb = np.asarray(extension.filter(ImageFilter.GaussianBlur(3)), dtype=float)
                        axis = np.array(bottom) - top
                        progress = np.sum((rgb - top) * axis, axis=2) / np.dot(axis, axis)
                        start, end = (0, 12) if box[0] == 0 else (8, 20)
                        # Integrate the front: a four-level dither can put its
                        # 50% crossing on a plateau, despite a tilted envelope.
                        positions = np.sum(1 - progress[:, start:end], axis=0)
                        self.assertGreater(float(np.polyfit(range(start, end), positions, 1)[0]), 0.2)
                        if stipple:
                            pixels = np.asarray(extension)
                            self.assertTrue(np.all(np.all(pixels == top, axis=2) | np.all(pixels == bottom, axis=2)))

    def test_hard_color_change_is_not_misread_as_a_smooth_gradient(self):
        page = Image.new("RGB", (160, 360), (20, 170, 60))
        page.paste((20, 60, 180), (0, 180, 160, 360))
        page.paste((200, 30, 30), (32, 0, 128, 360))
        out = resize_to_device(page, (200, 360), fill="white", edge_padding=True,
                               background_hint=(20, 60, 180))
        self.assertEqual(out.crop((0, 0, 20, 360)).getextrema(), ((20, 20), (60, 60), (180, 180)))

    def test_monochrome_gray_field_at_any_edge_supplies_both_margins(self):
        # Jigokuraku v1 ch1 p39 uses its bottom grey field to establish the
        # background; p40 has a left field and p41 a right and top field.
        boxes = ((0, 0, 8, 300), (192, 0, 200, 300),
                 (0, 0, 200, 8), (0, 292, 200, 300))
        for mode in ("RGB", "L"):
            for box in boxes:
                with self.subTest(mode=mode, box=box):
                    page = Image.new("L", (200, 300), 250)
                    page.paste(20, (0, 0, 200, 300))
                    page.paste(250, (10, 10, 190, 290))
                    page.paste(154, box)
                    page = page.convert(mode)
                    out = resize_to_device(page, (240, 300), fill=detect_fill(page), edge_padding=True)
                    expected = ((154, 154),) * 3 if mode == "RGB" else (154, 154)
                    self.assertEqual(out.crop((0, 0, 20, 300)).getextrema(), expected)
                    self.assertEqual(out.crop((220, 0, 240, 300)).getextrema(), expected)
                    self.assertEqual(out.crop((20, 0, 220, 300)).tobytes(), page.tobytes())

    def test_monochrome_gray_panels_do_not_supply_a_page_background(self):
        page = Image.new("L", (200, 300), 20)
        page.paste(154, (10, 10, 190, 290))
        page.paste(154, (199, 0, 200, 300))
        out = resize_to_device(page, (240, 300), fill="black", edge_padding=True)
        self.assertEqual(out.getpixel((0, 150)), 20)

    def test_white_paper_edge_takes_precedence_over_monochrome_gray_field(self):
        page = Image.new("L", (200, 300), 154)
        page.paste(20, (10, 10, 190, 290))
        page.paste(255, (0, 0, 200, 1))
        out = resize_to_device(page, (240, 300), fill=detect_fill(page), edge_padding=True)
        self.assertEqual(out.getpixel((0, 150)), 255)

    def test_a_spread_half_wider_than_the_canvas_keeps_its_own_width(self):
        # The usual case: half of a 1918x1400 spread. It reaches the render
        # height and stays wider than the canvas rather than being shrunk to
        # fit inside it.
        out = resize_to_device(_page(959, 1400), (1280, 1920), spread_half=True)
        self.assertEqual(out.size, (1315, 1920))

    def test_a_spread_half_is_never_padded(self):
        # 1918/2 = 959 wide; the shipped build ships these halves at 1162x1696
        # so the two butt together with no bar down the middle.
        out = resize_to_device(_page(959, 1400), KPW12, spread_half=True)
        self.assertEqual(out.size, (1162, 1696))

    def test_a_page_narrower_than_the_canvas_is_still_padded_out_to_it(self):
        out = resize_to_device(_page(1000, 1920), (1280, 1920), fill="white")
        self.assertEqual(out.size, (1280, 1920))

    def test_vertical_padding_stays_off_a_bottom_full_bleed_edge(self):
        # Chapter 10 page 12 of Usuzumi-no-Hate 02 has a solid black remnant at
        # the top after MAiC crop and artwork touching the bottom.  Once fitted
        # by width, all compensating height belongs above the page; centring it
        # used to manufacture a black strip below the artwork too.
        page = Image.new("RGB", (750, 1000), "black")
        page.paste((120, 120, 120), (0, 40, 750, 1000))
        out = resize_to_device(page, (700, 960), fill="black")
        self.assertEqual(out.size, (700, 960))
        self.assertEqual(out.getpixel((350, 959)), (120, 120, 120))
        self.assertEqual(out.getpixel((350, 0)), (0, 0, 0))

    def test_vertical_padding_stays_off_a_top_full_bleed_edge(self):
        page = Image.new("RGB", (750, 1000), "black")
        page.paste((120, 120, 120), (0, 0, 750, 960))
        out = resize_to_device(page, (700, 960), fill="black")
        self.assertEqual(out.getpixel((350, 0)), (120, 120, 120))
        self.assertEqual(out.getpixel((350, 959)), (0, 0, 0))

    def test_vertical_padding_remains_centred_when_both_edges_are_fields(self):
        page = Image.new("RGB", (750, 1000), "black")
        page.paste((120, 120, 120), (0, 40, 750, 960))
        out = resize_to_device(page, (700, 960), fill="black")
        self.assertEqual(out.getpixel((350, 0)), (0, 0, 0))
        self.assertEqual(out.getpixel((350, 959)), (0, 0, 0))

    def test_a_page_shaped_like_the_device_is_shrunk_to_fit_not_cropped(self):
        # A page close to the device ratio used to be centre-cropped to it.
        # It is brought down to the canvas whole instead: a page arrives here
        # framed the way the crop left it, and taking pixels off that frame is
        # a decision nothing shows the reader.
        out = resize_to_device(_page(1272, 1697), KPW12)
        self.assertEqual(out.size, KPW12)

    def test_a_cropped_page_keeps_the_margin_the_crop_preserved(self):
        # 1155x1595 is what the MAiC crop leaves of a real page (chapter 1,
        # 011.webp of Usuzumi-no-Hate) and its ratio lands 0.0095 from the
        # 1400x1920 canvas -- inside the old crop-to-fit band. Fitting it there
        # scaled the page up to 1933 tall and took 6 px off each of the top and
        # bottom, which is most of the 8 px margin the crop was told to keep.
        # The preview stops at the crop, so nothing ever showed that happening.
        canvas = (1400, 1920)
        out = resize_to_device(_framed_page(1155, 1595, margin=8), canvas, fill="white")
        self.assertEqual(out.size, canvas)
        # 8 px of margin on a page scaled by 1920/1595 is 9 px and more.
        self.assertGreaterEqual(_top_margin(out), 9)

    def test_an_oversized_page_is_brought_down_to_the_canvas(self):
        out = resize_to_device(_page(2400, 3000), KPW12)
        self.assertEqual(out.size, KPW12)

    def test_stretch_ignores_the_aspect_ratio(self):
        out = resize_to_device(_page(891, 1400), KPW12, stretch=True)
        self.assertEqual(out.size, KPW12)

    def test_upscale_off_leaves_a_small_page_alone(self):
        out = resize_to_device(_page(891, 1400), KPW12, upscale=False)
        self.assertEqual(out.size, (891, 1400))


class GradientSideExtensionTests(unittest.TestCase):
    """The repeating-field branch of the automatic gradient padding.

    A side whose gradient the crop detector also recognises is extended by
    reusing the page's own columns rather than a smoothed profile, so these
    cover what that reuse must and must not carry outwards.
    """

    DEPTH = 40
    WIDTH = 20
    BAR_TOP = 200
    BAR_BOTTOM = 209

    # An ordered dither the width of a screentone dot, so that blurring it
    # away leaves no ripple a real page would not have either.
    BAYER = (
        (0, 8, 2, 10),
        (12, 4, 14, 6),
        (3, 11, 1, 9),
        (15, 7, 13, 5),
    )

    def _field_page(self, bar=False, stipple=False, width=140, height=400, slope=0.5):
        """A diagonal gradient field, optionally with ink bleeding off it."""
        page = Image.new("L", (width, height))
        pixels = page.load()
        for y in range(height):
            for x in range(width):
                level = max(0.0, min(1.0, (y - slope * x) / float(height) * 1.6 - 0.3))
                if stipple == "diagonal":
                    dither = ((x + y) % 4) / 4.0
                elif stipple:
                    dither = self.BAYER[y % 4][x % 4] / 16.0
                else:
                    dither = None
                pixels[x, y] = (
                    round(255 * level) if dither is None
                    else (255 if dither < level else 0)
                )
        if bar:
            for y in range(self.BAR_TOP, self.BAR_BOTTOM):
                for x in range(width):
                    if x < 60 or x >= width - 60:
                        pixels[x, y] = 0
        return page.convert("RGB")

    def _extension(self, page, side):
        return _gradient_side_extension(
            page, side, self.DEPTH, (self.WIDTH, page.height), page.mode,
        ).convert("L")

    def test_the_extension_meets_the_page_at_its_own_edge_column(self):
        # The padding column touching the page must continue the page's edge
        # column, not one from the far side of the sampled field.
        page = self._field_page()
        gray = page.convert("L")
        for side in ("left", "right"):
            with self.subTest(side=side):
                extension = self._extension(page, side)
                seam_x = extension.width - 1 if side == "left" else 0
                page_x = 0 if side == "left" else page.width - 1
                differences = [
                    abs(extension.getpixel((seam_x, y)) - gray.getpixel((page_x, y)))
                    for y in range(page.height)
                ]
                self.assertLessEqual(sum(differences) / len(differences), 4.0)

    def test_ink_bleeding_off_the_edge_is_not_cloned_across_the_padding(self):
        # Padding is the page's field, not its artwork.  A frame rule that
        # runs off the edge stops at the edge; redrawing it in the margin
        # makes it longer than the artist drew it.
        page = self._field_page(bar=True)
        for side in ("left", "right"):
            with self.subTest(side=side):
                extension = self._extension(page, side)
                reference = self._extension(self._field_page(), side)
                for y in range(self.BAR_TOP, self.BAR_BOTTOM):
                    for x in range(extension.width):
                        self.assertLessEqual(
                            abs(
                                extension.getpixel((x, y))
                                - reference.getpixel((x, y))
                            ),
                            8,
                            f"{side} padding carries the bar at ({x}, {y})",
                        )

    def test_the_repeat_keeps_the_page_s_own_dot_lattice(self):
        # What the repeat looks like on a device: the screentone in the margin
        # must run the same way as the screentone on the page.  Reflecting the
        # field rather than repeating it turns every diagonal the other way.
        page = self._field_page(stipple="diagonal", slope=0.0)
        gray = page.convert("L")

        def diagonal_bias(image, x0, x1):
            """How far the lattice leans one way rather than the other."""
            leaning = 0
            for y in range(1, image.height - 1):
                for x in range(x0, x1 - 1):
                    value = image.getpixel((x, y))
                    leaning += value == image.getpixel((x + 1, y + 1))
                    leaning -= value == image.getpixel((x + 1, y - 1))
            return leaning

        for side in ("left", "right"):
            with self.subTest(side=side):
                extension = self._extension(page, side)
                on_page = diagonal_bias(gray, 0, self.DEPTH)
                in_margin = diagonal_bias(extension, 0, extension.width)
                self.assertGreater(abs(on_page), page.height)
                self.assertGreater(
                    in_margin * on_page,
                    0,
                    f"{side} padding mirrors the page's screentone lattice",
                )

    def test_a_stippled_field_is_extended_without_being_smoothed(self):
        # The ink guard must not average away the screentone it protects.
        page = self._field_page(stipple=True)
        for side in ("left", "right"):
            with self.subTest(side=side):
                values = set(self._extension(page, side).getdata())
                self.assertTrue(values <= {0, 255}, sorted(values)[:8])


class PaddingGradientFieldTests(unittest.TestCase):
    """What ``_padding_gradient_side_depths`` may take for a page field."""

    @staticmethod
    def _shaded_panels_on_a_black_page():
        """Gachiakuta v17 ch142 p1 in miniature, at page size.

        Read down the left edge: black page, a frame rule, a panel whose wall
        shades from dark to light down a band by the edge, its bottom rule, a
        black gutter, another rule, and a white panel.  One column of it is a
        black-to-white transition; the gutter says the black is the page and
        the shading is inside a frame.
        """
        page = Image.new("L", (1115, 1600), 0)
        page.paste(230, (0, 290, 1115, 292))
        for y in range(294, 1070):
            page.paste(10 + round(130 * (y - 294) / 775), (0, y, 60, y + 1))
        page.paste(90, (60, 294, 1115, 1070))
        page.paste(230, (0, 1070, 1115, 1072))
        page.paste(230, (0, 1084, 1115, 1086))
        for i in range(12):
            page.paste(round(120 + 135 * i / 11), (0, 1088 + i, 1115, 1089 + i))
        page.paste(255, (0, 1100, 1115, 1600))
        return page.convert("RGB")

    @staticmethod
    def _gradient_page_with_a_panel_border():
        """Kemono Jihen v3 ch9 p23 in miniature: a real page field, from black
        at the top to white at the bottom, with one panel border drawn across
        it.  The field carries on beyond the line, so it is still the field."""
        page = Image.new("L", (1115, 1600), 0)
        for y in range(1600):
            page.paste(round(255 * y / 1599), (0, y, 60, y + 1))
        page.paste(90, (60, 60, 1115, 1540))
        page.paste(0, (0, 1000, 1115, 1003))
        return page.convert("RGB")

    def test_shading_inside_frames_on_a_black_page_is_not_a_field(self):
        self.assertEqual(
            _padding_gradient_side_depths(self._shaded_panels_on_a_black_page())["left"],
            0,
        )

    def test_a_panel_border_across_a_page_field_leaves_it_a_field(self):
        self.assertGreater(
            _padding_gradient_side_depths(self._gradient_page_with_a_panel_border())["left"],
            0,
        )

class SpreadPlanTests(unittest.TestCase):
    def test_the_six_kemono_spreads_are_recognised(self):
        for size in ((1918, 1400), (1917, 1400), (1782, 1400)):
            self.assertEqual(spread_plan(size, KPW12), "split", size)

    def test_a_portrait_page_is_left_alone(self):
        self.assertEqual(spread_plan((891, 1400), KPW12), "single")

    def test_a_barely_wide_page_is_left_alone(self):
        # 1.16 is KCC's threshold: below it a landscape page is one page.
        self.assertEqual(spread_plan((1150, 1000), KPW12), "single")
        self.assertEqual(spread_plan((1170, 1000), KPW12), "split")

    def test_a_very_wide_page_is_rotated_rather_than_cut(self):
        # KCC bisects only below 1.8; wider than that it is a panorama, and
        # cutting it in half would cut a panel.
        self.assertEqual(spread_plan((2000, 1000), KPW12), "rotate")

    def test_no_rotate_cuts_a_panorama_instead_of_turning_it(self):
        # The "No rotate" option: a reader who never wants to tilt the
        # device would rather have the two halves than the sideways page.
        self.assertEqual(spread_plan((2000, 1000), KPW12, False), "split")
        self.assertEqual(spread_plan((1170, 1000), KPW12, False), "split")
        self.assertEqual(spread_plan((1150, 1000), KPW12, False), "single")
        self.assertEqual(spread_plan((891, 1400), KPW12, False), "single")

    def test_a_small_landscape_insert_still_counts_as_a_spread(self):
        # 712x512 is 1.39 -- inside the split band.  Recorded because the
        # earlier "wider than 1.5x the median page" heuristic left these alone
        # and KCC does not.
        self.assertEqual(spread_plan((712, 512), KPW12), "split")


class SplitTests(unittest.TestCase):
    def test_a_uniform_black_fold_gets_the_device_probed_sparse_signal(self):
        import numpy as np
        selected = set(np.random.default_rng(170171).permutation(np.arange(0, 128, 2))[:51])
        for base, shade in ((0, 32), (1, 32), (8, 32), (15, 32)):
            for mode in ("L", "RGB"):
                with self.subTest(base=base, mode=mode):
                    image = Image.new(mode, (20, 256), base if mode == "L" else (base,) * 3)
                    before = image.tobytes()
                    marked = add_black_fold_preview_signal(image, "x", 10)
                    for y in range(256):
                        for x in range(20):
                            value = shade if 9 <= x < 11 and y % 128 in selected else base
                            expected = value if mode == "L" else (value,) * 3
                            self.assertEqual(marked.getpixel((x, y)), expected)
                    self.assertEqual(image.tobytes(), before)

    def test_black_fold_signal_leaves_real_ink_and_paper_rows_untouched(self):
        image = Image.new("RGB", (20, 1000), (1, 1, 1))
        for y, colour in ((0, (255, 255, 255)), (4, (40, 0, 0))):
            image.putpixel((7, y), colour)
        marked = add_black_fold_preview_signal(image, "x", 10)
        self.assertEqual(marked.getpixel((10, 10)), (32, 32, 32))
        for y in (0, 4):
            self.assertEqual(marked.crop((0, y, 20, y + 1)).tobytes(),
                             image.crop((0, y, 20, y + 1)).tobytes())

    def test_black_fold_signal_does_not_change_ordinary_or_textured_joins(self):
        for value in (40, 80, 255):
            image = Image.new("L", (20, 256), value)
            self.assertIs(add_black_fold_preview_signal(image, "x", 10), image)
        image = Image.new("L", (20, 256), 0)
        for y in range(0, 256, 2):
            image.paste(12, (0, y, 20, y + 1))
        self.assertIs(add_black_fold_preview_signal(image, "x", 10), image)

    def test_black_fold_signal_matches_successful_probe_03_exactly(self):
        import numpy as np
        from tools.kfx_uniform_black_fold_probe import fine_signal_variant

        image = Image.new("L", (40, 256), 1)
        expected = fine_signal_variant(image, 1, 40, 32, "noise")
        actual = add_black_fold_preview_signal(image, "x", 20)
        self.assertEqual(actual.tobytes(), expected.tobytes())
        rows = np.asarray(actual)[:, 19] > 1
        self.assertFalse((rows[:-1] & rows[1:]).any())

    def test_black_fold_signal_transposes_with_the_cut(self):
        image = Image.new("L", (20, 256), 1)
        vertical = add_black_fold_preview_signal(image, "x", 10)
        horizontal = add_black_fold_preview_signal(
            image.transpose(Image.Transpose.TRANSPOSE), "y", 10)
        self.assertEqual(vertical.transpose(Image.Transpose.TRANSPOSE).tobytes(),
                         horizontal.tobytes())

    def test_black_fold_signal_rejects_invalid_or_edge_cuts(self):
        image = Image.new("L", (20, 256), 1)
        for axis, position in (("x", 0), ("x", 20), ("y", 0),
                               ("y", 256), ("z", 10), ("x", "bad")):
            self.assertIs(add_black_fold_preview_signal(image, axis, position), image)

    def test_preview_predictor_requires_both_ink_and_continuity(self):
        likely = Image.new("L", (6, 100), 255)
        likely.paste(80, (2, 0, 4, 40))
        self.assertTrue(spread_preview_likely(likely, "x", 3))
        self.assertAlmostEqual(
            spread_preview_edge_metrics(likely, "x", 3)["joint_ink"], 0.4
        )

        sparse = Image.new("L", (6, 100), 255)
        sparse.paste(80, (2, 0, 4, 10))
        self.assertFalse(spread_preview_likely(sparse, "x", 3))

        discontinuous = Image.new("L", (6, 100), 255)
        discontinuous.paste(40, (2, 0, 3, 50))
        discontinuous.paste(180, (3, 0, 4, 50))
        self.assertFalse(spread_preview_likely(discontinuous, "x", 3))

        dense = Image.new("L", (6, 100), 255)
        dense.paste(40, (2, 0, 3, 100))
        dense.paste(180, (3, 0, 4, 100))
        self.assertTrue(spread_preview_likely(dense, "x", 3))

    def test_preview_predictor_rejects_an_invalid_cut(self):
        image = Image.new("L", (6, 10), 80)
        self.assertEqual(
            spread_preview_edge_metrics(image, "x", 0),
            {
                "joint_ink": 0.0, "solid_ink": 0.0,
                "continuity": 0.0, "deep_black": 0.0,
            },
        )

    def test_preview_predictor_corrects_a_featureless_black_fold(self):
        # Device regression: Berserk 04 image070-071 has a starry black sky at
        # the fold.  Its old ink/continuity signals all looked positive, but
        # Kindle did not expose Preview Double Page Spread.  Auto must match
        # this join instead of treating solid black as evidence of continuity.
        image = Image.new("L", (6, 100), 0)
        metrics = spread_preview_edge_metrics(image, "x", 3)
        self.assertEqual(metrics["deep_black"], 1.0)
        self.assertFalse(spread_preview_likely(image, "x", 3, metrics=metrics))

    def test_rent_04_confirmed_textured_fold_is_untouched(self):
        positive = dict(joint_ink=.526, solid_ink=.519, continuity=.522, deep_black=.110)
        self.assertTrue(spread_preview_likely_from_metrics(positive))
        for changes in (
            dict(joint_ink=.638, solid_ink=.501, continuity=.617),
            dict(joint_ink=.570),
            dict(continuity=.500),
            dict(deep_black=.25),
            dict(joint_ink=.98, solid_ink=.97, continuity=.99, deep_black=.95),
        ):
            with self.subTest(changes=changes):
                self.assertFalse(spread_preview_likely_from_metrics({**positive, **changes}))

    def test_rent_07_dense_low_agreement_spread_preview_exception(self):
        for signal in (
            dict(joint_ink=.844, solid_ink=.827, continuity=.156, deep_black=.002),
            dict(joint_ink=.8427, solid_ink=.8255, continuity=.1453, deep_black=.001),
        ):
            self.assertFalse(spread_preview_likely_from_metrics(signal))
            for change in (
                dict(joint_ink=.77, solid_ink=.76),
                dict(joint_ink=.92, solid_ink=.90),
                dict(joint_ink=.89),
                dict(continuity=.19),
                dict(deep_black=.021),
            ):
                with self.subTest(signal=signal, change=change):
                    self.assertTrue(spread_preview_likely_from_metrics({**signal, **change}))

    def test_device_probe_cases_remain_separated(self):
        # Final pre-encode edge measurements. Each label is the result seen on
        # a physical Kindle with pixel matching disabled. The Usuzumi entries
        # are every included split spread in volume 01.
        cases = (
            ("Tower 38", 0.056, 0.034, 0.898, False),
            ("Tower 41", 0.638, 0.501, 0.617, False),
            ("Tower 44", 0.523, 0.466, 0.536, False),
            ("Tower 66", 0.691, 0.269, 0.074, False),
            ("Tower 85", 0.408, 0.396, 0.908, True),
            ("Kaede to Suzu ch1 p024", 0.442, 0.414, 0.676, False),
            ("Usuzumi ch1 p002", 0.922, 0.893, 0.296, True),
            ("Usuzumi ch2 p007", 0.804, 0.789, 0.504, True),
            ("Usuzumi ch2 p020", 0.714, 0.651, 0.284, True),
            ("Usuzumi ch5 p021", 0.974, 0.973, 0.347, True),
            ("Usuzumi ch7 p002", 0.962, 0.960, 0.273, True),
            ("Usuzumi ch7 p006", 0.827, 0.802, 0.317, True),
        )
        for name, joint, solid, continuity, expected in cases:
            actual = spread_preview_likely_from_metrics({
                "joint_ink": joint,
                "solid_ink": solid,
                "continuity": continuity,
            })
            self.assertEqual(actual, expected, name)

    def test_matching_the_join_uses_the_darker_pixel_on_both_sides(self):
        image = Image.new("L", (6, 3), 255)
        for y, values in enumerate(((40, 220), (180, 70), (90, 90))):
            image.putpixel((2, y), values[0])
            image.putpixel((3, y), values[1])

        matched = match_split_join(image, "x", 3)

        self.assertEqual(
            [(matched.getpixel((2, y)), matched.getpixel((3, y))) for y in range(3)],
            [(40, 40), (70, 70), (90, 90)],
        )
        self.assertEqual(matched.getpixel((1, 0)), 255)
        self.assertEqual(matched.getpixel((4, 0)), 255)
        self.assertEqual(image.getpixel((3, 0)), 220)  # source object is untouched

    def test_matching_a_horizontal_cut_works_the_same_way(self):
        image = Image.new("L", (3, 6), 255)
        image.putpixel((1, 2), 30)
        image.putpixel((1, 3), 200)
        matched = match_split_join(image, "y", 3)
        self.assertEqual(matched.getpixel((1, 2)), 30)
        self.assertEqual(matched.getpixel((1, 3)), 30)

    def test_an_edge_is_not_a_join(self):
        image = _page(6, 3)
        self.assertIs(match_split_join(image, "x", 0), image)
        self.assertIs(match_split_join(image, "x", 6), image)

    def test_right_to_left_puts_the_right_half_first(self):
        image = _page(1918, 1400)
        image.paste(Image.new("RGB", (959, 1400), (10, 10, 10)), (0, 0))
        image.paste(Image.new("RGB", (959, 1400), (250, 250, 250)), (959, 0))
        halves = split_spread(image, righttoleft=True)
        self.assertEqual([h.size for h in halves], [(959, 1400), (959, 1400)])
        self.assertEqual(halves[0].getpixel((10, 10)), (250, 250, 250))
        self.assertEqual(halves[1].getpixel((10, 10)), (10, 10, 10))

    def test_left_to_right_puts_the_left_half_first(self):
        image = _page(1918, 1400)
        image.paste(Image.new("RGB", (959, 1400), (10, 10, 10)), (0, 0))
        image.paste(Image.new("RGB", (959, 1400), (250, 250, 250)), (959, 0))
        halves = split_spread(image, righttoleft=False)
        self.assertEqual(halves[0].getpixel((10, 10)), (10, 10, 10))

    def test_an_odd_width_is_padded_before_the_cut(self):
        # Otherwise the halves differ by a pixel and no longer butt together.
        image = pad_to_even(_page(1917, 1400))
        self.assertEqual(image.size, (1918, 1400))
        self.assertEqual([h.size for h in split_spread(image)], [(959, 1400), (959, 1400)])

    def test_an_even_page_is_returned_unchanged(self):
        image = _page(1918, 1400)
        self.assertIs(pad_to_even(image), image)

    def test_rotation_turns_a_panorama_upright(self):
        self.assertEqual(rotate_page(_page(2000, 1000)).size, (1000, 2000))


class CustomSplitTests(unittest.TestCase):
    def test_the_cut_lands_where_the_user_put_it(self):
        plan = custom_split_plan((1918, 1400), KPW12,
                                 {"axis": "x", "split": 700, "width": 1918, "height": 1400})
        self.assertEqual(plan, ("x", 700))

    def test_a_cut_placed_on_a_larger_page_is_rescaled(self):
        # The crop runs before the split, so the page is usually smaller than
        # it was when the user drew the line; the cut keeps its position in the
        # page rather than its pixel offset.
        plan = custom_split_plan((1600, 1200), KPW12,
                                 {"axis": "x", "split": 700, "width": 1918, "height": 1400})
        self.assertEqual(plan, ("x", 584))  # 700 / 1918 of the way across

    def test_a_page_the_right_way_round_for_the_device_is_not_cut(self):
        self.assertIsNone(custom_split_plan((891, 1400), KPW12,
                                            {"axis": "x", "split": 400,
                                             "width": 891, "height": 1400}))

    def test_the_cut_never_lands_on_an_edge(self):
        self.assertEqual(custom_split_plan((1918, 1400), KPW12,
                                           {"axis": "x", "split": 0,
                                            "width": 1918, "height": 1400}),
                         ("x", 1))
        self.assertEqual(custom_split_plan((1918, 1400), KPW12,
                                           {"axis": "x", "split": 99999,
                                            "width": 1918, "height": 1400}),
                         ("x", 1917))

    def test_missing_axis_follows_the_page_shape(self):
        self.assertEqual(custom_split_plan((1918, 1400), KPW12, {"split": 700})[0], "x")

    def test_splitting_at_a_position_keeps_reading_order(self):
        image = _page(1000, 500)
        image.paste(_page(300, 500, (10, 10, 10)), (0, 0))
        image.paste(_page(700, 500, (250, 250, 250)), (300, 0))
        first, second = split_at(image, "x", 300, righttoleft=True)
        self.assertEqual((first.size, second.size), ((700, 500), (300, 500)))
        self.assertEqual(first.getpixel((10, 10)), (250, 250, 250))
        first, second = split_at(image, "x", 300, righttoleft=False)
        self.assertEqual((first.size, second.size), ((300, 500), (700, 500)))

    def test_a_vertical_cut_splits_top_from_bottom(self):
        first, second = split_at(_page(500, 1000), "y", 400, righttoleft=False)
        self.assertEqual((first.size, second.size), ((500, 400), (500, 600)))


class RenderHeightTests(unittest.TestCase):
    """The height a KFX page is rendered at, and why it is not the screen.

    Every one of the fourteen Amazon store comics measured ships its pages
    1920 px tall, whatever the layout block around them is -- from 1153x1730 to
    1801x2560, none of which is any Kindle's screen.  The device does the last
    reduction itself, and doing it there is what keeps flat white flat: a page
    handed over at exactly the panel size leaves the renderer nothing to
    resample, and its near-white values come out as visible dither.
    """

    def test_the_canvas_is_lifted_to_the_page_height(self):
        self.assertEqual(page_render_canvas(KPW12)[1], 1920)

    def test_the_page_is_the_store_shape_rather_than_the_screen(self):
        # Amazon ships one page size per book, 1920 tall, at its own art's
        # width: 1280 for Spy x Family, 1338, 1347, 1350, 1351 for others.
        # 1400 clears the widest of them, so a volume is padded a little
        # rather than reduced, and the screen left over goes to the reader.
        self.assertEqual(page_render_canvas(KPW12), (1400, 1920))

    def test_a_screen_narrower_than_that_keeps_its_own_shape(self):
        # The page must not come out wider than the screen it is read on.
        self.assertEqual(page_render_canvas((1200, 1920)), (1200, 1920))

    def test_a_canvas_already_that_tall_is_left_alone(self):
        self.assertEqual(page_render_canvas((1400, 1920)), (1400, 1920))

    def test_a_taller_canvas_is_not_cut_down(self):
        # A device with more pixels than the standard keeps them; the standard
        # is a floor for the render, not a cap on the device.
        self.assertEqual(page_render_canvas((1648, 2560)), (1648, 2560))


class FillTests(unittest.TestCase):
    def test_a_light_page_pads_white(self):
        self.assertEqual(detect_fill(_page(400, 600, (250, 250, 250))), "white")

    def test_a_dark_page_pads_black(self):
        self.assertEqual(detect_fill(_page(400, 600, (5, 5, 5))), "black")

    def test_one_white_paper_edge_pads_white_beside_black_art(self):
        # Art that bleeds to one edge leaves the other side its paper margin.
        # A black bar against that white edge reads as a defect, while white
        # against the bleeding art reads as the page's own margin.
        page = _page(400, 600, (10, 10, 10))
        page.paste("white", (0, 0, 30, 600))

        self.assertEqual(detect_fill(page), "white")

    def test_art_touching_every_edge_still_pads_black(self):
        page = _page(400, 600, (10, 10, 10))
        page.paste("white", (0, 0, 30, 400))

        self.assertEqual(detect_fill(page), "black")

    def test_an_explicit_choice_wins(self):
        self.assertEqual(detect_fill(_page(400, 600, (250, 250, 250)), "black"), "black")


if __name__ == "__main__":
    unittest.main()
