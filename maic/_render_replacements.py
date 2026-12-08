"""Preserve device-verified native page images across a rebuild."""
from __future__ import annotations

import base64
import hashlib
import io
from pathlib import Path
from PIL import Image

KEY = "render-replacements"
MAX_IMAGE_BYTES = 12 * 1024 * 1024

def _key(path):
    return str(path).replace("\\", "/").casefold()

def apply_render_replacements(source_dir, groups, book_format, reading_direction, log_fn=None):
    """Return groups with exact-size, source-verified JPEG replacements for one format.

    Run after page preparation, before identities and container data are built.
    Neither the original source nor the input group objects are changed.
    """
    from .sidecar import load_sidecar

    data = load_sidecar(source_dir, auto_migrate=False).get(KEY)
    if data is None:
        return groups
    if not isinstance(data, dict):
        raise ValueError(f"{KEY}: expected a path-to-replacement object")
    wanted = {}
    for rel, rule in data.items():
        if not isinstance(rule, dict) or rule.get("scope") not in ("all", "kfx", "mobi"):
            raise ValueError(f"{KEY}: invalid rule for {rel}")
        if rule["scope"] not in ("all", book_format):
            continue
        k = _key(rel)
        if k in wanted:
            raise ValueError(f"{KEY}: duplicate rule for {rel}")
        wanted[k] = rule
    if not wanted:
        return groups
    hits = {k: [] for k in wanted}
    for gi, group in enumerate(groups):
        for pi, page in enumerate(group):
            k = _key(page.get("rel", ""))
            if k in hits:
                hits[k].append((gi, pi, page))
    out = [list(group) for group in groups]
    for rel, rule in wanted.items():
        frames = rule.get("frames")
        rows = hits[rel]
        if not rows or not isinstance(frames, list) or len(rows) != len(frames):
            raise ValueError(f"{KEY}: page or facing-half count changed for {rel}")
        direction = str(reading_direction or "rtl").strip().lower()
        if len(rows) != 1 and rule.get("reading-direction") != direction:
            raise ValueError(f"{KEY}: reading direction changed for {rel}")
        with Path(rows[0][2]["path"]).open("rb") as source:
            source_hash = hashlib.file_digest(source, "sha256").hexdigest()
        if source_hash != rule.get("source-sha256"):
            raise ValueError(f"{KEY}: the source image changed for {rel}")
        for frame, (gi, pi, page) in zip(frames, rows, strict=True):
            encoded = frame.get("jpeg-base64") if isinstance(frame, dict) else None
            if not isinstance(encoded, str) or len(encoded) > MAX_IMAGE_BYTES * 4 // 3:
                raise ValueError(f"{KEY}: invalid JPEG payload for {rel}")
            jpeg = base64.b64decode(encoded, validate=True)
            if hashlib.sha256(jpeg).hexdigest() != frame.get("sha256"):
                raise ValueError(f"{KEY}: replacement data changed for {rel}")
            base_size = (page["width"], page["height"])
            layout = frame.get("page-layout")
            with Image.open(io.BytesIO(jpeg)) as im:
                new_size = im.size
                if im.format != "JPEG":
                    raise ValueError(f"{KEY}: replacement must be JPEG for {rel}")
                if layout is not None:
                    # Opt-in for a verified full-sheet Paperwhite viewport;
                    # do not change the shape of a spread half or other profile.
                    full_width = layout == "paperwhite-full-width" and new_size == (1440, 1920)
                    trimmed_sides = (
                        layout == "paperwhite-trim-side-padding"
                        and new_size[1] == 1920 and 1190 <= new_size[0] < 1400
                    )
                    if len(rows) != 1 or base_size != (1400, 1920) or not (full_width or trimmed_sides):
                        raise ValueError(f"{KEY}: select the original device profile for {rel}")
                elif new_size != base_size:
                    raise ValueError(f"{KEY}: select the original device profile for {rel}")
                im.verify()
            patched = dict(page, data=jpeg, width=new_size[0], height=new_size[1])
            patched.pop("thumb_data", None)
            patched.pop("thumb_size", None)
            out[gi][pi] = patched
        if log_fn:
            log_fn(f"SIDECAR RENDER: {book_format.upper()} confirmed replacement for {rel} ({len(rows)} frame(s))")
    return out
