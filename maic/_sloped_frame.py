"""Centered pages with a single, clean, sloping screened side field."""
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class SlopedFrame:
    size: tuple
    box: tuple
    side: str
    trim: tuple
    phase: float
    depth: int


def _seam_error(gray, edge, rows, cols, dy):
    """Compare the known pixels before each candidate patch with the seam."""
    donor_y = np.clip(rows[None, :] - dy[:, None], 0, len(gray) - 1)
    samples = gray[donor_y[:, :, None], cols[:, None, :]]
    return np.mean((samples - edge[rows]) ** 2, axis=(1, 2))


def _extend_fade(field, width, slope):
    """Continue a verified strip to the right. Slope is dy/dx in this orientation."""
    h, depth = field.shape[:2]
    gray = np.asarray(Image.fromarray(field).convert("L"), dtype=np.float32)
    detail = gray - cv2.GaussianBlur(gray, (0, 0), max(1., h / 1600))
    # Measure grain on the ramp itself, excluding long solid ends.
    level = gray.mean(axis=1)
    active = np.flatnonzero((level > 12) & (level < 243))
    if depth < 8 or not active.size or np.mean(np.abs(detail[active])) < 3:
        # A smooth ramp may be nonlinear. Translate its actual edge profile
        # with subpixel precision, retaining the original colour channels.
        rows = np.arange(h, dtype=np.float32)[:, None]
        y = rows - np.float32(slope) * np.arange(1, width + 1, dtype=np.float32)
        return cv2.remap(field[:, -1:], np.zeros_like(y), y, cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_REPLICATE)

    # Translate whole patches by integer vectors. The fade determines the
    # approximate shift, while the print pattern determines its exact phase.
    # No mirroring, per-column shear or interpolation of the dots.
    overlap = min(4, depth // 4)
    step = min(16, depth // 3)
    result = np.empty((h, width, *field.shape[2:]), field.dtype)
    edge = gray[:, -overlap:].copy()
    energy = np.mean(detail[active] ** 2)
    # Bound the search on upscaled scans. Always allow a full patch, even
    # for the last partial tile, so width changes don't restart the grain.
    rows = active[::max(1, (len(active) + 511) // 512)]
    offsets = np.arange(-3, 4)
    starts = np.arange(max(overlap, depth - 80), depth - step + 1)
    sx = np.repeat(starts, len(offsets))
    cols = sx[:, None] + np.arange(-overlap, 0)
    for x in range(0, width, step):
        length = min(step, width - x)
        shifts = slope * (depth + x - sx)
        dy = np.rint(shifts).astype(int) + np.tile(offsets, len(starts))
        drift = np.abs(dy - shifts)
        # A regular screen has a translation that agrees across the ramp.
        # Keep that phase throughout the strip instead of splicing dot rows.
        error = _seam_error(gray, edge, rows, cols, dy)
        score = error / (2 * energy) + .025 * drift
        best = int(score.argmin())
        periodic = score[best] < .25
        # Match irregular grain locally to avoid repeating whole bands.
        stride = h if periodic else 2 * step
        for top in range(0, h, stride):
            bottom = min(h, top + stride)
            yy = np.arange(top, bottom)
            if not periodic:
                error = _seam_error(gray, edge, yy, cols, dy)
                best = int(np.argmin(error + drift ** 2))
            donor = np.clip(yy - dy[best], 0, h - 1)
            start = sx[best]
            result[top:bottom, x:x+length] = field[donor, start:start+length]
            edge[top:bottom] = gray[donor, start+step-overlap:start+step]
    return result


def plan_sloped_frame(image, canvas, margin_pct):
    w, h = image.size
    if min(w, h) < 450 or not canvas:
        return None
    from .autonomous import _bright_scan_side_trim

    trim_l, trim_r = _bright_scan_side_trim(image)
    gray = np.asarray(image.convert("L"))
    for side, a, trim in (("right", gray[:, trim_l:w-trim_r], (trim_l, trim_r)),
                          ("left", gray[:, trim_l:w-trim_r][:, ::-1], (trim_r, trim_l))):
        aw = a.shape[1]
        n = max(20, round(aw * .024))
        if (a[:, :max(5, n//2)] > 45).mean() > .006:
            continue
        lane = a[:, -n:]
        if (lane[:round(.15*h)] > 220).mean() < .75 or (lane[-round(.15*h):] < 32).mean() < .94:
            continue
        slopes, mids = [], []
        profiles = []
        for cols in np.array_split(np.arange(n), 5):
            p = lane[:, cols].mean(axis=1)
            p = cv2.GaussianBlur(p.reshape(-1, 1), (1, 0), 0, sigmaY=max(3, h*.006)).ravel()
            if np.maximum(0, np.diff(p)).sum() > 28:
                break
            ys = np.flatnonzero(p < 127)
            if not len(ys):
                break
            y = int(ys[0])
            hi = np.flatnonzero(p < 220)
            lo = np.flatnonzero(p < 32)
            if not len(hi) or not len(lo) or not .17*h < y < .68*h or lo[0]-hi[0] < .075*h:
                break
            mids.append(y)
            profiles.append((float(cols.mean()), p))
        if len(profiles) != 5:
            continue
        xs = [v[0] for v in profiles]
        for level in (205, 127, 45):
            crossings = [int(np.flatnonzero(p < level)[0]) for _, p in profiles]
            phase, intercept = np.polyfit(xs, crossings, 1)
            if max(abs(y-phase*x-intercept) for x,y in zip(xs,crossings)) > max(6,h*.008):
                break
            slopes.append(phase)
        if len(slopes) != 3 or min(slopes) < .40 or max(slopes) > 3 or max(slopes)-min(slopes) > 1.15:
            continue
        ys0 = max(int(.44*h), max(mids)+round(.09*h))
        rows = a[ys0:round(.92*h), :]
        ink = rows > 50
        valid = ink.any(axis=1)
        if valid.mean() < .85:
            continue
        ll = ink[valid].argmax(axis=1)
        rr = aw - ink[valid, ::-1].argmax(axis=1)
        l, r = int(np.median(ll)), int(np.median(rr))
        if not .02*aw <= l <= .15*aw or not .86*aw <= r <= .985*aw:
            continue
        if min((abs(ll-l)<=max(3,aw*.004)).mean(), (abs(rr-r)<=max(3,aw*.004)).mean()) < .79:
            continue
        # Find the vertical panel envelope in the corridor with no fade.
        left_safe, right_safe = round(.09*aw), round(.21*aw)
        live = (a[:, left_safe:right_safe] > 50).sum(axis=1)
        active = live >= max(5, round((right_safe-left_safe)*.035))
        dense = np.convolve(active.astype(int), np.ones(9, dtype=int), "same") >= 7
        hit = np.flatnonzero(dense)
        if not len(hit):
            continue
        top, bottom = int(hit[0])-3, int(hit[-1])+4
        if not .035*h < top < .19*h or not .83*h < bottom < .98*h:
            continue
        # Check for detached artwork outside the envelope in the other safe
        # part of the page, independently of the sloping screened corner.
        safe = a[:, :round(.21*aw)] > 85
        vpad = round((bottom-top) * (margin_pct/100) / max(.8, 1-2*margin_pct/100))
        top, bottom = max(0, top-vpad), min(h, bottom+vpad)
        if safe[:top].sum() > max(18, aw*.03) or safe[bottom:].sum() > max(18, aw*.03):
            continue
        width = round((bottom-top)*canvas[0]/canvas[1])
        x0 = round((l+r-width)/2)
        x1 = x0+width
        if not 0 < x1-aw <= .045*aw or x0 < -.035*aw or x0 > l-4:
            continue
        return SlopedFrame((w,h), (x0,top,x1,bottom), side, trim, float(np.median(slopes)), n)
    return None


def render_sloped_frame(image, canvas, plan, resample):
    w, h = image.size
    ow, oh = plan.size
    sx, sy = w/ow, h/oh
    l, t, r, b = plan.box
    l, r = round(l*sx), round(r*sx)
    t, b = round(t*sy), round(b*sy)
    trim0, trim1 = (round(x*sx) for x in plan.trim)
    # Work in a right-facing orientation, reverting it after compositing.
    a = np.asarray(image)
    if plan.side == "left":
        a = a[:, ::-1]
    a = a[:, trim0:w-trim1]
    width = a.shape[1]
    add_right = r-width
    canvas_img = Image.new(image.mode, (r-l,b-t), 0)
    canvas_img.paste(Image.fromarray(a[t:b, max(l,0):]), (max(0,-l),0))
    if add_right > 0:
        depth = max(1, round(plan.depth*sx))
        slab = _extend_fade(a[:, -depth:], add_right, plan.phase*sy/sx)
        canvas_img.paste(Image.fromarray(slab[t:b]),(width-l,0))
    if plan.side == "left":
        canvas_img = canvas_img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return canvas_img.resize(canvas,resample)

@dataclass(frozen=True)
class EdgeAnchoredFrame:
    size: tuple
    side: str
    edge: int
    trim_opposite: int
    phase: float
    left: int
    right: int
    depth: int


def plan_edge_anchored_frame(image, canvas):
    """Detect a panel running to one scan edge, opposite a screened gutter."""
    w, h = image.size
    if not (w >= 500 and .52*h < w < .76*h):
        return None
    from .autonomous import _bright_scan_side_trim

    trims = _bright_scan_side_trim(image)
    # Require confirmed scanner glare: the untrimmed first columns are not
    # safe donors. This narrowly targets asymmetric white-to-black scans.
    luminance = np.asarray(image.convert("L"))
    for side, trim, end, a in (("left", *trims, luminance),
                               ("right", *trims[::-1], luminance[:, ::-1])):
        if trim != 3:
            continue
        a = a[:,trim:w-end]
        aw = a.shape[1]
        outer = a[:, :round(.045*aw)]
        if (outer[:round(.35*h)] >= 245).mean() < .993 or (outer[-round(.17*h):] < 35).mean() < .99:
            continue
        left_start, left_end = round(.046*aw), round(.13*aw)
        rule = (a[:round(.39*h),left_start:left_end] < 75).mean(axis=0)
        left = int(rule.argmax()) + left_start
        if rule.max() < .82:
            continue
        far = a[-round(.23*h):, -4:]
        if (far < 45).mean() < .14:
            continue
        short = a[:, :min(left-6, round(.041*aw))]
        crosses = []
        for flags in np.array_split(np.arange(short.shape[1]), 5):
            p = short[:, flags].mean(axis=1)
            p = cv2.GaussianBlur(p.reshape(-1,1),(1,0),0,sigmaY=h*.007).ravel()
            if np.maximum(np.diff(p),0).sum() > 20:
                break
            y = [np.flatnonzero(p < k)[0] for k in (205,127,45)]
            if not .37*h < y[0] < y[1] < y[2] < .85*h or y[2]-y[0] < .10*h:
                break
            crosses.append((flags.mean(),y))
        if len(crosses) != 5:
            continue
        slopes = [np.polyfit([x for x,_ in crosses],[ys[i] for _,ys in crosses],1)[0] for i in range(3)]
        phase = float(np.median(slopes))
        if not .12 < phase < 1.7:
            continue
        shift = round((canvas[0]*h/canvas[1] - left-aw)/2)
        if not 2 <= shift <= round(.075*w) or aw+shift > canvas[0]*h/canvas[1]:
            continue
        return EdgeAnchoredFrame((w,h),side,trim,end,phase,left,aw,short.shape[1])
    return None


def _clean_dark_scan_rim(field, trim):
    """Remove residual scanner glare in a rendered copy of a solid black tail."""
    h, depth = field.shape[:2]
    rim = min(2 * trim, depth // 4)
    if not rim:
        return
    colors = field[..., None] if field.ndim == 2 else field[..., :3]
    # Measure the actual ink away from the scanner edge. Preserve near-black
    # shades and reject textured fields, even if the whole strip looks dark.
    sample = colors[-max(1, h // 10):, rim:]
    ink = np.median(sample, axis=(0, 1)).astype(np.int16)
    if ink.max() > 16 or np.mean(sample == ink) < .98:
        return
    delta = colors.astype(np.int16) - ink
    # Work up from the bottom only as far as the last dots of the fade.
    solid = np.mean(delta[:, depth//2:] == 0, axis=(1, 2)) >= .98
    marked = np.flatnonzero(~solid | (np.max(np.abs(delta), axis=(1, 2)) > 6))
    start = int(marked[-1]) + 1 if marked.size else 0
    if h - start < h // 12:
        return
    tail = delta[start:]
    if np.mean(tail[:, rim:] == 0) < .98:
        return
    # Require a persistent light column, not isolated compression noise.
    if not np.any(np.all(np.median(tail[:, :rim], axis=0) >= 2, axis=1)):
        return
    colors[start:, :rim] = ink
    # Glare can flare out briefly. Stop at the first clean pixel on each
    # row, leaving detached marks in the interior alone.
    lighter = np.all(tail[:, rim-1:] > 0, axis=2)
    colors[start:, rim-1:][np.logical_and.accumulate(lighter, axis=1)] = ink


def render_edge_anchored_frame(image, canvas, plan, resample):
    """Move the whole printed page, keeping scale and both ends intact."""
    w,h = image.size
    ow,oh = plan.size
    sx,sy = w/ow,h/oh
    trim,end = round(plan.edge*sx),round(plan.trim_opposite*sx)
    a = np.asarray(image)
    if plan.side == "right":
        a = a[:,::-1]
    a = a[:,trim:w-end]
    width = a.shape[1]
    scale = canvas[1]/h
    shift = round((canvas[0]/scale - (plan.left+plan.right)*sx)/2)
    if not 1 < shift <= round(.075*ow*sx) or (width+shift)*scale > canvas[0]+.01:
        return None
    # Clean the remaining scan halo before sampling so it can't be repeated
    # in the new margin. The original image stays untouched.
    assembled = np.empty((h, width + shift, *a.shape[2:]), dtype=a.dtype)
    assembled[:, shift:] = a
    depth = max(1, round(plan.depth*sx))
    field = assembled[:, shift:shift+depth]
    _clean_dark_scan_rim(field, trim)
    # The edge is on the left here, so outward motion decreases y.
    assembled[:, :shift] = _extend_fade(field[:, ::-1], shift, -plan.phase*sy/sx)[:, ::-1]
    ink = Image.fromarray(assembled).resize((round((width+shift)*scale),canvas[1]),resample)
    page = Image.new(image.mode,canvas,255 if image.mode=="L" else "white")
    page.paste(ink,(0,0))
    if plan.side == "right":
        page = page.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return page


def plan_terminal_screen_frame(image, canvas, margin_pct):
    """Center a terminal framed row above a lower corner screened field."""
    w,h = image.size
    if w < 500 or not .53*h < w < .75*h:
        return None
    data = np.asarray(image.convert("L"))
    for side, a in (("left", data), ("right", data[:,::-1])):
        x = round(.036*w)
        strip = a[:, :x]
        if (strip[:round(.58*h)] < 35).mean() < .985 or (strip[-round(.055*h):] > 230).mean() < .96:
            continue
        if (a[-round(.04*h):,-round(.06*w):] < 35).mean() < .985:
            continue
        # The lower corner must be a monotone, neutral screen, not line art.
        points = []
        for cols in np.array_split(np.arange(x),5):
            p = strip[:,cols].mean(1)
            p = cv2.GaussianBlur(p.reshape(-1,1),(1,0),0,sigmaY=h*.006).ravel()
            if np.maximum(0,-np.diff(p)).sum() > 19:
                break
            levels = [int(np.flatnonzero(p>k)[0]) for k in (45,127,205)]
            if not .67*h < levels[0] < levels[2] < .90*h or levels[2]-levels[0] < .045*h:
                break
            points.append((cols.mean(), levels))
        if len(points)!=5:
            continue
        phase = float(np.median([np.polyfit([p[0] for p in points],
                              [p[1][k] for p in points],1)[0] for k in range(3)]))
        if not .17 < phase < 1.8:
            continue

        # The non-fading half shows the panel's hard bottom edge and a
        # continuous black gutter just before its top.
        field = (a[:,round(.51*w):round(.89*w)] > 155).mean(1)
        bottom = None
        for y in range(round(.88*h), round(.965*h)):
            if np.median(field[y-20:y]) >= .52 and np.max(field[y+3:y+20]) < .16:
                bottom = y+3
                break
        if bottom is None or np.percentile(field[bottom+4:],98) > .26:
            continue
        starts = [y for y in range(round(.65*h), round(.755*h))
                  if np.max(field[y-16:y-4]) < .07 and np.median(field[y+5:y+25]) > .52]
        if not starts:
            continue
        start = starts[-1]
        hot = a[start+14:start+44] > 150
        lefts = hot.argmax(1)
        left = round(float(np.median(lefts)))
        segment = a[start+25:bottom-16] > 150
        rights = w-segment[:,::-1].argmax(1)
        right = round(float(np.median(rights)))
        if not .035*w < left < .14*w or not .84*w < right < .97*w:
            continue
        if (abs(lefts-left)<=3).mean() < .70 or (abs(rights-right)<=4).mean() < .85:
            continue
        # The bottom row is useful for finding the crop, not necessarily
        # for centering: an earlier panel can run to the physical scan edge.
        prior = a[:start-24] > 150
        ends = w-prior[:,::-1].argmax(1)
        begins = prior.argmax(1)
        bleeds = prior.any(1) & (ends >= w-2) & (abs(begins-left) <= 5)
        wide = np.convolve(bleeds.astype(np.uint8), np.ones(29,dtype=np.uint8),"valid") >= 23
        if wide.sum() >= round(.035*h):
            right = w
            left = round(float(np.median(begins[bleeds])))
        b = bottom + round(bottom*margin_pct/100/max(.8,1-margin_pct/100))
        width = round(b*canvas[0]/canvas[1])
        l = round((left+right-width)/2)
        r = l+width
        if not -round(.062*w) <= l <= round(.007*w) or not w < r <= w+round(.072*w):
            continue
        return SlopedFrame((w,h),(l,0,r,b),side,(0,0),phase,x)
    return None


def render_terminal_screen_frame(image, canvas, plan, resample):
    w,h = image.size
    ow,oh = plan.size
    sx,sy = w/ow,h/oh
    x0,_,x1,y1 = plan.box
    origin = round(x0*sx)
    add = max(0,-origin)
    right,bottom = round(x1*sx),round(y1*sy)
    a = np.asarray(image)
    if plan.side == "right":
        a = a[:,::-1]
    # The opposite upper panels already run into the scan edge. The added
    # canvas there is plain black, never a continuation of printed artwork.
    img = Image.new(image.mode,(right-origin,bottom),0)
    img.paste(Image.fromarray(a[:bottom,max(0,origin):]),(add,0))
    if add:
        depth = max(8,round(plan.depth*sx))
        donor = np.ascontiguousarray(a[:, :depth][:, ::-1])
        slab = _extend_fade(donor,add,-plan.phase*sy/sx)[:, ::-1][:bottom]
        img.paste(Image.fromarray(slab),(0,0))
    if plan.side=="right":
        img=img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return img.resize(canvas,resample)
