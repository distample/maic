"""Conservative, page-level black/paper calibration for neutral scans."""
from io import BytesIO

from PIL import Image, ImageChops


def contrast_levels(image):
    """Measure black and paper, not the relative amount of art on the page."""
    w, h = image.size
    x, y = w // 16, h // 16
    sample = image.crop((x, y, w - x, h - y))
    sample.thumbnail((384, 384), Image.Resampling.BOX)
    if sample.mode != "L":
        red, green, blue = sample.convert("RGB").split()
        spread = ImageChops.lighter(ImageChops.difference(red, green),
                                   ImageChops.difference(red, blue))
        if sum(spread.histogram()[17:]) > sample.width * sample.height * .015:
            return None
    bins = sample.convert("L").histogram()
    count = sum(bins)
    values, acc = [], 0
    for value, amount in enumerate(bins):
        acc += amount
        while len(values) < 2 and acc >= count * (.018, .94)[len(values)]:
            values.append(value)
        if len(values) == 2:
            break
    black, paper = values
    # Dark scenes and near-blank pages don't have reliable black/paper anchors.
    return (black, paper) if black <= 120 and paper >= 180 and paper - black >= 95 else None


def reference_levels(data):
    with Image.open(BytesIO(data)) as image:
        levels = contrast_levels(image)
    if levels is None:
        raise ValueError("Choose a black-and-white reference page with both dark ink and light paper")
    return levels


def contrast_lut(levels, reference):
    if levels is None:
        return None
    black, paper = levels
    rb, rp = reference
    if max(abs(rb - black), abs(rp - paper)) <= 3:
        return None
    # Cap both lift and gain. Do not histogram-match midtones or invent missing detail.
    lift = max(-22, min(22, rb - black))
    gain = max(.8, min(1.25, (rp - rb) / (paper - black)))
    return [max(0, min(255, round(black + lift + (v - black) * gain))) for v in range(256)]


def apply_contrast(image, lut):
    return image.point(lut * len(image.getbands()))
