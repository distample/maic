"""Conservative centering for framed pages with a one-sided lower corner tone."""
from math import ceil


def _step_corner_crop(rgb, canvas, margin_pct):
    """Center a framed page by cropping only, when a clean side changes tone.

    Require a sustained black-to-white step on one outer edge, a dark
    opposite edge, paired vertical borders and a long bottom border. Do not
    extrapolate art, stretch the page, or synthesize a strip on either side.
    """
    import numpy as np

    h, w = rgb.shape[:2]
    cw, ch = canvas
    mono = rgb.min(axis=2)
    if np.quantile(rgb.max(2).astype('int16') - mono, .90) > 22:
        return None
    band = max(3, round(.009*w))
    edges = (mono[:, :band], mono[:, -band:])
    for side, edge in enumerate(edges):
        white = (edge >= 203).mean(1) >= .90
        hits = np.flatnonzero(white)
        if not len(hits):
            continue
        step = int(hits[0])
        if not .58*h <= step <= .84*h:
            continue
        dark = (edge <= 28).mean(1) >= .93
        other = (edges[1-side] <= 28).mean(1) >= .93
        if min(dark[:step-4].mean(), white[step+4:].mean(), other.mean()) < .98:
            continue
        middle = mono[round(h*.12):step-round(h*.05)] >= 60
        active = middle.sum(1) >= .16*w
        if active.mean() < .74:
            continue
        middle = middle[active]
        coords = (middle.argmax(1), w-middle[:, ::-1].argmax(1))
        tol = max(3, round(w*.012))
        bounds = []
        for xs in coords:
            bins = np.bincount(xs, minlength=w+1)
            peak = int(np.argmax(np.convolve(bins, np.ones(2*tol+1), mode="same")))
            close = np.abs(xs-peak) <= tol
            if close.mean() >= .88:
                bounds.append(int(round(float(np.median(xs[close])))))
        if len(bounds) != 2:
            continue
        l, r = bounds
        imbalance = l+r-w
        if not .012*w <= abs(imbalance) <= .065*w or not .78*w <= r-l <= .94*w:
            continue
        x0, x1 = max(0, imbalance), w+min(0, imbalance)
        # Confirm every removed column is field, including below the step.
        cut = mono[:, :x0] if x0 else mono[:, x1:]
        white_side_cut = (side == 0 and x0 > 0) or (side == 1 and x1 < w)
        if (cut[:step-4] <= 33).mean() < .995:
            continue
        if ((cut[step+4:] >= 195) if white_side_cut else (cut[step+4:] <= 33)).mean() < .995:
            continue
        corridor = mono[:, l+tol:r-tol]
        top_rows = np.flatnonzero((corridor[:step] >= 60).mean(1) >= .18)
        seams = (np.abs(np.diff(corridor.astype('int16'), axis=0)) > 105).mean(1)
        bottom_rows = np.flatnonzero((seams >= .52) & (np.arange(h-1) >= .91*h))
        if not len(top_rows) or not len(bottom_rows):
            continue
        t, b = int(top_rows[0]), int(bottom_rows[-1])+1
        if not (.022*h <= t <= .10*h and b < .979*h):
            continue
        top = max(0, t-ceil(max(.008, float(margin_pct)/100)*h))
        bottom = min(h, b+ceil(max(.015, float(margin_pct)/100)*h)+1)
        # If the crop is slightly wider than the viewport, retain extra native
        # height rather than stretch or remove more side content.
        bottom = max(bottom, top+ceil((x1-x0)*ch/cw))
        if bottom >= h or h-(bottom-top) < .025*h:
            continue
        width = min(cw, round((x1-x0)*ch/(bottom-top)))
        if width < .93*cw:
            continue
        return (x0/w, top/h, x1/w, bottom/h), width, ch, None
    return None


def plan_corner_frame(image, canvas, margin_pct):
    """Return a normalized crop box, output dimensions and horizontal placement.

    Require a pair of repeated vertical panel edges and a black peripheral
    field that only opens into a tone at one bottom corner. Full-bleed art,
    full-height gradients, unstable frame edges and explicit page edits are not
    candidates. Prefer a tighter frame envelope only while corner tone remains.
    """
    import numpy as np

    w, h = image.size
    cw, ch = map(int, canvas)
    if w < 250 or h < 350 or w >= h:
        return None
    sample_w = min(w, 640)
    sample_h = round(h * sample_w / w)
    if sample_h > 1600:
        return None
    from PIL import Image
    rgb = np.asarray(image.convert("RGB").resize((sample_w, sample_h), Image.Resampling.BOX))
    crop_only = _step_corner_crop(rgb, (cw, ch), margin_pct)
    if crop_only is not None:
        return crop_only
    band = max(3, round(sample_w * .009))
    edge = np.stack((rgb[:, :band], rgb[:, -band:]))
    dark = np.mean(edge.max(axis=3) <= 26, axis=2)
    bright = np.mean(edge.min(axis=3) >= 92, axis=2)
    split = round(sample_h * .76)
    if np.min(np.mean(dark[:, :split] >= .97, axis=1)) < .98:
        return None
    lower = np.mean(bright[:, split:] >= .50, axis=1)
    side = int(np.argmax(lower))
    if lower[side] < .22 or np.mean(dark[1-side] >= .97) < .985:
        return None
    # Stable leftmost/rightmost substantial panel pixels on independent rows.
    gray = rgb.min(axis=2)
    middle = gray[round(sample_h * .12):round(sample_h * .81)]
    active = middle >= 60
    active_rows = active.sum(axis=1) >= .16 * sample_w
    if active_rows.mean() < .57:
        return None
    active = active[active_rows]
    left = active.argmax(axis=1)
    right = sample_w - active[:, ::-1].argmax(axis=1)
    tolerance = max(3, round(sample_w * .012))
    bounds = []
    for xs in (left, right):
        best = int(np.argmax(np.convolve(np.bincount(xs, minlength=sample_w+1),
                                         np.ones(2*tolerance+1), mode="same")))
        agreed = np.abs(xs-best) <= tolerance
        if agreed.mean() < .72:
            return None
        bounds.append(float(np.median(xs[agreed])))
    l, r = bounds
    # Use the widest sustained frame rather than an incidental inset or speck.
    # A materially wider frame on other rows makes the estimate ambiguous.
    if np.mean(left < l-tolerance) > .04 or np.mean(right > r+tolerance) > .04:
        return None
    if not (.60 * sample_w <= r-l <= .95 * sample_w and min(l, sample_w-r) >= 2*band):
        return None
    offset = (l+r-sample_w) * (1 if side == 0 else -1)
    if not .018 * sample_w <= offset <= .18 * sample_w:
        return None
    tight = _trimmed_corner_plan(rgb, bounds, side, (cw, ch), margin_pct)
    if tight is not None:
        return tight
    # Anchor the toned side to the physical edge: no new gradient, no side seam.
    new_w = round(cw * sample_w / (sample_w+offset))
    scaled_height = h * new_w / w
    trim = max(0., 1. - ch / scaled_height)
    top = np.flatnonzero(np.mean(rgb.max(axis=2) > 30, axis=1) >= .008)
    if trim > 0 and (not len(top) or ceil(trim*sample_h) + ceil(
            max(.008, float(margin_pct)/100) * ch * sample_h / scaled_height
            ) + 2 > int(top[0])):
        return None
    return (0., trim, 1., 1.), new_w, min(ch, round(scaled_height)), (0 if side == 0 else cw-new_w)


def _trimmed_corner_plan(rgb, bounds, side, canvas, margin_pct):
    """Trim safe outer paper, never synthesize or remove the whole tone."""
    import numpy as np

    h, w = rgb.shape[:2]
    cw, ch = canvas
    l, r = bounds
    gray = rgb.max(axis=2)
    # Find the vertical envelope in the frame corridor, not the corner tone.
    # Count a few pixels per row so that isolated light JPEG flecks do not win.
    core = gray[:, ceil(l):int(r)]
    rows = np.flatnonzero(np.mean(core > 48, axis=1) >= .24)
    top_ink = np.flatnonzero(np.mean(core[:h//2] > 35, axis=1) >= .005)
    if not len(rows) or not len(top_ink) or top_ink[0] < .035*h or rows[-1] > .95*h:
        return None
    guard = ceil(max(.013, float(margin_pct)/100) * h)
    top, bottom = max(0, int(top_ink[0])-guard), min(h, int(rows[-1])+guard+1)
    if h - (bottom-top) < .075*h:
        return None

    mid = (l+r)/2
    # Center the panel envelope, not the retained rectangle. Pin the tone
    # to the paper edge: an added strip on that side creates a black seam.
    half = (bottom-top)*cw/(2*ch)
    if (side == 0 and mid < half) or (side == 1 and w-mid < half):
        return None
    x0, x1 = max(0., mid-half), min(float(w), mid+half)
    if min(l-x0, x1-r) < max(3, .025*w):
        return None
    # The solid side must be safe to trim; only the proven lower tone may
    # contribute pixels outside the requested box.
    tone_edge = ceil(l) if side == 0 else int(r)
    tone_start = round(h*.76)
    tone = gray[tone_start:, :tone_edge] if side == 0 else gray[tone_start:, tone_edge:]
    keep = (gray[tone_start:bottom, ceil(x0):tone_edge] if side == 0
            else gray[tone_start:bottom, tone_edge:int(x1)])
    if not keep.size or np.count_nonzero(keep>=64) < max(75, .045*np.count_nonzero(tone>=64)):
        return None
    # Do not clip a bright top title or anything bright on the opposite side.
    exposed = gray.copy()
    if side == 0:
        exposed[tone_start:, :min(w, tone_edge+ceil(.14*w))] = 0
    else:
        exposed[tone_start:, max(0, tone_edge-ceil(.14*w)):] = 0
    if any(np.count_nonzero(a>=58) > 6 for a in (
            exposed[:top], exposed[bottom:], exposed[top:bottom, :int(x0)],
            exposed[top:bottom, ceil(x1):])):
        return None

    nw = min(cw, round((x1-x0)*ch/(bottom-top)))
    return (x0/w, top/h, x1/w, bottom/h), nw, ch, (0 if side == 0 else cw-nw)


def render_corner_frame(image, canvas, plan, method):
    from PIL import Image

    box, width, height, x = plan
    cw, ch = map(int, canvas)
    iw, ih = image.size
    left, top, right, bottom = box
    image = image.resize((width, height), method,
                         box=(left*iw, top*ih, right*iw, bottom*ih))
    if x is None:
        return image
    output = Image.new(image.mode, (cw, ch), "black")
    output.paste(image, (x, ch-height))
    return output
