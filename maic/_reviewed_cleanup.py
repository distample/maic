"""Volume-local, opt-in cleanup decisions for manually verified source scans.

Unlisted or modified inputs go through the ordinary detectors. A verified
empty list is meaningful: a reviewer checked that category for this scan.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

CATEGORIES = ("page-numbers", "logos")


def profile_path(source_dir):
    base = Path(os.path.normpath(source_dir))
    return base.with_name(base.name + ".cleanup.json")


def load_review(source_dir):
    p = profile_path(source_dir)
    try:
        if p.stat().st_size > 4_000_000:
            return {}
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("schema") != 1:
        return {}
    pages = data.get("pages")
    return pages if isinstance(pages, dict) else {}


def confirmed_regions(raw, size, review):
    """Return only categories whose digest, dimensions and masks validate."""
    if not isinstance(review, dict) or review.get("size") != list(size):
        return {}
    if review.get("sha256") != hashlib.sha256(raw).hexdigest():
        return {}
    w, h = size
    result = {}
    for kind in CATEGORIES:
        rules = review.get(kind)
        if not isinstance(rules, list) or len(rules) > 16:
            continue
        masks = []
        for rule in rules:
            if not isinstance(rule, dict):
                break
            box, color = rule.get("box"), rule.get("color")
            if not (isinstance(box, list) and len(box) == 4
                    and all(type(v) is int for v in box)
                    and isinstance(color, list) and len(color) == 3
                    and all(type(v) is int and 0 <= v <= 255 for v in color)):
                break
            l, t, r, b = box
            peripheral = (t >= h * .78) if kind == "page-numbers" else (b <= h * .22)
            if not (0 <= l < r <= w and 0 <= t < b <= h and peripheral
                    and (r-l)*(b-t) <= w*h*.04):
                break
            masks.append((box, tuple(color)))
        else:
            result[kind] = masks
    return result



def policy_matches(path, entry, policy, reader):
    """Only enable unusual cover/spread policy for the reviewed source bytes."""
    if not isinstance(entry, dict) or entry.get("policy") != policy:
        return False
    try:
        return entry.get("sha256") == hashlib.sha256(reader(path)).hexdigest()
    except (OSError, ValueError):
        return False

def review_at_path(path, scope, raw, size, allowed_roots, pages=None):
    """Match the authorized selected source, never a caller-supplied relPath."""
    from .path_access import is_under_allowed_root

    if not scope or not is_under_allowed_root(scope, allowed_roots):
        return {}, {}
    archive, sep, internal = str(path).partition("||")
    root, outer = Path(scope).resolve(), Path(archive).resolve()
    if root.is_file():
        if outer != root or not sep:
            return {}, {}
        rel = internal
    else:
        try:
            rel = outer.relative_to(root).as_posix()
        except ValueError:
            return {}, {}
        if sep:
            rel = Path(rel).with_suffix("").as_posix() + "/" + internal
    if not is_under_allowed_root(profile_path(root), allowed_roots):
        # A profile beside an allowed volume is permitted only at its fixed
        # lexical name; do not follow a link outside that parent.
        profile = profile_path(root)
        if profile.resolve().parent != root.parent:
            return {}, {}
    if pages is None:
        pages = load_review(root)
    row = pages.get(rel.replace("\\", "/").lower())
    return confirmed_regions(raw, size, row), row if isinstance(row, dict) else {}


def paint_review(image, masks):
    from PIL import ImageDraw

    if masks:
        draw = ImageDraw.Draw(image)
        for (l, t, r, b), color in masks:
            draw.rectangle((l, t, r - 1, b - 1), fill=color)
    return image


def number_decision(masks, row):
    boxes = [box for box, _ in masks]
    labels = {
        f"R{i:02d}": rule["digits"] for i, rule in enumerate(row.get("page-numbers", []), 1)
        if isinstance(rule.get("digits"), str) and rule["digits"].isdigit()
    }
    return {"has_page_number": bool(boxes), "boxes": boxes, "recognizedDigits": labels,
            "selectedIds": [f"R{i:02d}" for i in range(1, len(boxes) + 1)],
            "confidence": 1.0 if boxes else 0.0, "source": "reviewed"}


def logo_matches(masks):
    return [{"id": f"R{i:02d}", "box": box, "label": "Reviewed logo",
             "profile": "reviewed", "action": "remove", "threshold": 1.0,
             "score": 1.0} for i, (box, _) in enumerate(masks, 1)]
