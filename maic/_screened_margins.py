"""Continue short monochrome screen transitions shared by both page margins."""

import cv2
import numpy as np
from PIL import Image


def _transition(strip, band):
    """Locate a single fade with solid shoulders. Columns run edge first."""
    h = len(strip)
    edge = strip[:, :band]
    profile = cv2.GaussianBlur(edge.mean(axis=1), (1, 0), h * .006).ravel()
    center = int(np.argmax(profile > 127))
    radius = round(.095 * h)
    if not .15 * h < center < .87 * h:
        return None
    start, end = center - radius, center + radius
    # A small logo in a flat part of the margin must not narrow the sample
    # for the entire page. Never copy any of those rows into the extension.
    if (np.mean(edge[:start] > 32) > .025 or np.mean(edge[end:] < 223) > .025):
        return None
    ramp = profile[start:end]
    if (not .025 * h < np.count_nonzero((ramp > 32) & (ramp < 223)) < .1 * h
            or np.maximum(0, -np.diff(ramp)).sum() > 32):
        return None
    sample = strip[start:end]
    collar = radius // 5
    bad = ((sample[:collar].mean(axis=0) > 12)
           | (sample[-collar:].mean(axis=0) < 243))
    depth = int(np.argmax(bad)) if bad.any() else sample.shape[1]
    if depth < 2 * band:
        return None
    sample = sample[:, :depth]
    # Both collars may be clean even though a stroke crosses the interior.
    # Check every donor column at a scale above the printed dots.
    tone = cv2.GaussianBlur(sample.astype(np.float32), (0, 0), h * .0016, sigmaY=h * .0052)
    if np.any(np.maximum(0, -np.diff(tone, axis=0)).sum(axis=0) > 55):
        return None
    return center, sample


def _extend_patch(sample, width, slope):
    """Place one forward strip, matching its last column to the seam."""
    rows, depth = sample.shape
    if depth <= width:
        return None
    ends = np.arange(max(width, depth // 2), depth)
    if slope:
        # A jagged diagonal is a single moving ink boundary, not grain.
        # Preserve whole teeth and transport the two endpoints to the
        # extrapolated heights without reflecting or repeating the pattern.
        front = np.argmax(sample > 127, axis=0)
        target = front[0] + slope * width
        # Take a slightly shorter section so that the nearest large tooth
        # does not recur at a fixed distance from the original.
        span = max(1, round(width * .8))
        error = abs(front[ends] - front[0]) + abs(front[ends - span] - target)
        stop = ends[np.argmin(error)]
        cols = np.rint(np.linspace(stop - span, stop, width)).astype(int)
        shifts = np.linspace(target - front[cols[0]], front[0] - front[cols[-1]], width)
        if slope < 0:
            # At the high end a long downward tooth can cancel the whole
            # rise. Lift the group by its measured relief, tapering to zero
            # at the join. Keep the descending end on the page-wide slope.
            relief = np.ptp(np.percentile(front, [10, 90]))
            lift = min(relief * .55, width * 2, target * .65)
            shifts -= lift * np.minimum(1, np.linspace(2, 0, width))
        indices = np.arange(rows)[:, None] - np.rint(shifts).astype(int)
        return sample[indices.clip(0, rows - 1), cols]

    error = np.abs(sample[:, ends].astype(np.int16) - sample[:, :1]).mean(axis=0)
    stop = ends[np.argmin(error)]
    patch = sample[:, stop - width:stop]
    if np.percentile(sample.std(axis=1), 90) < 22:
        # Some smooth screens curl into the last few scan columns. Carry
        # their local tone across the join while keeping the printed dots.
        # The last column alone can carry a white scanner fringe. Use
        # several adjacent columns so it cannot turn into a horizontal line.
        n = max(3, depth // 6)
        reference = np.median(sample[:, :n], axis=1, keepdims=True)
        local = cv2.GaussianBlur(sample.astype(np.float32), (0, 1), n / 3)
        grain = patch - local[:, stop - width:stop]
        edge = cv2.GaussianBlur(sample[:, :3].mean(axis=1), (1, 0), 1.3)
        reference = reference + (edge - reference) * np.linspace(0, 1, width) ** 4
        patch = np.clip(np.rint(reference + grain), 0, 255).astype(np.uint8)
    return patch


def paired_screen(image):
    """Locate matching printed transitions on opposite sides of the page."""
    w, h = image.size
    if h < 500 or w < 100 or image.mode not in ("L", "RGB"):
        return None
    band = max(4, round(.012 * w))
    depth = 4 * band
    edges = []
    for side, x in enumerate((0, w - depth)):
        strip = image.crop((x, 0, x + depth, h))
        if side:
            strip = strip.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if image.mode == "RGB" and np.any(np.ptp(np.asarray(strip), axis=2) > 10):
            return None
        edges.append(np.asarray(strip.convert("L")))
    white_top = np.median(edges[0][:h // 20, :band]) > 127
    transitions = []
    for strip in edges:
        if white_top:
            strip = 255 - strip
        if np.median(strip[:h // 20, :band]) > 20 or np.median(strip[-h // 20:, :band]) < 235:
            return None
        transition = _transition(strip, band)
        if transition is None:
            return None
        transitions.append(transition)

    delta = transitions[1][0] - transitions[0][0]
    diagonal = abs(delta) > .03 * h
    if diagonal and not .07 * h < abs(delta) < .30 * h:
        return None
    for _, sample in transitions:
        ink = sample > 127
        crossings = np.diff(ink, axis=0).sum(axis=0)
        if diagonal:
            front = np.argmax(ink, axis=0)
            if (np.mean(crossings == 1) < .75
                    or np.ptp(np.percentile(front, [10, 90])) < h * .025
                    or np.median(np.abs(np.diff(front))) < 1):
                return None
        elif np.median(crossings) < 4:
            return None
    return transitions, white_top, delta / w if diagonal else 0


def has_rounded_screen_ends(image):
    """A short screen that curves back on both edges ends within the scan."""
    screen = paired_screen(image)
    if screen is None or screen[2]:
        return False
    n = max(1, round(image.width * .002))
    for _, sample in screen[0]:
        if np.percentile(sample.std(axis=1), 90) >= 22:
            return False
        # Compare each end to the nearby interior after suppressing dots.
        # A tilted fade has opposite offsets on the two sides. A rounded
        # one recedes on both for a sustained part of the transition.
        interior = np.median(sample[:, 3*n:6*n], axis=1)
        delta = sample[:, :n].mean(axis=1) - interior
        smooth = cv2.GaussianBlur(delta, (1, 0), image.height * .0025).ravel()
        start = int(np.argmax(interior > 30))
        if smooth[start:start + round(image.height * .01)].mean() > -30:
            return False
    return True


def paired_screened_margins(image, left_width, right_width):
    """Return two margins only when both have enough clean sample columns."""
    widths = left_width, right_width
    if min(widths) < 1 or max(widths) > image.width * .045:
        return None
    screen = paired_screen(image)
    if screen is None:
        return None
    transitions, white_top, slope = screen
    margins = []
    for side, ((center, sample), width) in enumerate(zip(transitions, widths)):
        patch = _extend_patch(sample, width, slope if side else -slope)
        if patch is None:
            return None
        start = center - len(sample) // 2
        margin = np.zeros((image.height, width), dtype=np.uint8)
        margin[start:start + len(sample)] = patch
        margin[start + len(sample):] = 255
        if white_top:
            margin = 255 - margin
        margins.append(Image.fromarray(margin[:, ::-1] if side else margin).convert(image.mode))
    return margins, bool(slope) and not white_top
