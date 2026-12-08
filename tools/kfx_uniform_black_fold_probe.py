"""Build a small, multi-variant diagnostic through the ORIGINAL KFX pipeline.

No manual KFX layout construction: build_kfx_from_dir does the source walk,
splitting, encoding, page layout, thumbnails and container. Whole spreads are
prepared at the pipeline's render height once, without cropping or stretching.
Automatic preview correction is disabled ONLY for this diagnostic, so it cannot
overwrite controlled variant signals. The last visible white marker is a
diagnostic control, never a production recommendation.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image, ImageDraw, ImageFont


VARIANTS = (
    ("baseline", "00. Контроль: без сигнала", 0, 0, 0),
    ("weak8", "01. Старый слабый сигнал: 8 / 4 px / 10%", 4, 10, 8),
    ("light32", "02. Сигнал 32 / 4 px / 10%", 4, 10, 32),
    ("light64", "03. Сигнал 64 / 4 px / 10%", 4, 10, 64),
    ("light128", "04. Сигнал 128 / 4 px / 10%", 4, 10, 128),
    ("wide128", "05. Сигнал 128 / 8 px / 50%", 8, 50, 128),
    ("white_control", "06. ЗАМЕТНЫЙ белый контроль / 16 px / 50%", 16, 50, 255),
)


LOW_VISIBILITY_VARIANTS = (
    ("known32", "00. Проверенный пунктир 32 — контроль", "block", 4, 10, 32),
    ("fine32", "01. Одиночные точки 32 / 4 px / 10%", "even", 4, 10, 32),
    ("noise32", "02. Нерегулярное зерно 32 / 4 px / 10%", "noise", 4, 10, 32),
    ("thin32", "03. Тонкое зерно 32 / 1 px / 40%", "noise", 1, 40, 32),
    ("smooth16", "04. Сплошной мягкий стык 16 / 2 px", "smooth", 2, 100, 16),
    ("smooth32", "05. Сплошной мягкий стык 32 / 4 px", "smooth", 4, 100, 32),
    ("edge_witness", "06. Контроль полных краёв — белые метки", "edge", 4, 10, 32),
)


def fine_signal_variant(image, band, coverage, shade, kind):
    """Test fine-grained/continuous signals instead of 13-pixel dash blocks."""
    if kind not in {"even", "noise", "smooth"}:
        raise ValueError("unknown fine signal kind")
    # Reuse validation, but not the block-shaped result.
    signal_variant(image, band, coverage, shade)
    a = np.asarray(image)
    out = a.copy()
    centre = image.width // 2
    positions = np.arange(image.height) % 128
    count = max(1, round(128 * coverage / 100))
    if kind == "smooth":
        selected = np.ones(image.height, dtype=bool)
    elif kind == "even":
        chosen = np.floor(np.arange(count) * 128 / count).astype(int)
        selected = np.isin(positions, chosen)
    else:
        if count > 64:
            raise ValueError("fine noise coverage must not exceed 50%")
        # Reproducible, separated single-row marks; no vertical dash runs.
        rng = np.random.default_rng(170171)
        chosen = rng.permutation(np.arange(0, 128, 2))[:count]
        selected = np.isin(positions, chosen)
    selected &= a[:, centre - band:centre + band].max(axis=1) < 16
    for k in range(band):
        left, right = centre - 1 - k, centre + k
        level = max(1, round(shade / (2 ** k))) if kind == "smooth" else shade
        shared = np.maximum(np.maximum(a[selected, left], a[selected, right]), level)
        out[selected, left] = shared
        out[selected, right] = shared
    return Image.fromarray(out)


def edge_witness_variant(image):
    """Visible geometry control ONLY: mark the exact decoded page boundaries."""
    out = signal_variant(image, 4, 10, 32)
    a = np.asarray(out).copy()
    a[:3, :] = 255
    a[-3:, :] = 255
    a[:, :3] = 255
    a[:, -3:] = 255
    # Short ticks at each half's inner top/bottom corner, without labels.
    mid = image.width // 2
    for x in (mid - 24, mid):
        a[6:10, x:x + 24] = 255
        a[-10:-6, x:x + 24] = 255
    return Image.fromarray(a)


def signal_variant(image, band, coverage, shade):
    """Mirrored diagnostic marks, without modifying non-black rows."""
    if image.mode != "L" or image.width % 2:
        raise ValueError("expects a grayscale spread with equal halves")
    if not (0 < band <= image.width // 2 and 0 < coverage <= 100 and 0 < shade <= 255):
        raise ValueError("invalid signal parameters")
    a = np.asarray(image)
    out = a.copy()
    centre = image.width // 2
    selected = (np.arange(image.height) % 128) < round(128 * coverage / 100)
    selected &= a[:, centre - band:centre + band].max(axis=1) < 16
    for k in range(band):
        left, right = centre - 1 - k, centre + k
        shared = np.maximum(np.maximum(a[selected, left], a[selected, right]), shade)
        out[selected, left] = shared
        out[selected, right] = shared
    return Image.fromarray(out)


def audit_declared_page_boxes(book, half_size):
    """Check actual serialized image/leaf/viewport sizes, not just JPEG headers."""
    styles = {str(f.fid): f.value for f in book.fragments.get_all(ftype="$157")}
    images = {str(f.fid): f.value for f in book.fragments.get_all(ftype="$164")}
    records = []

    def walk(node, bounds=()):
        if not hasattr(node, "get"):
            return
        if node.get("$66") is not None and node.get("$67") is not None:
            bounds = bounds + ((int(node["$66"]), int(node["$67"])),)
        entity = images.get(str(node.get("$175", "")))
        if entity is not None and (entity.get("$422"), entity.get("$423")) == half_size:
            style = styles.get(str(node.get("$157", "")), {})
            leaf = (int(style["$56"]), int(style["$57"]))
            if leaf != half_size or not bounds or any(b != half_size for b in bounds):
                raise AssertionError(f"unexpected page frame: {leaf}, {bounds}, expected {half_size}")
            records.append({"entity": str(node["$175"]), "image_size": list(half_size),
                            "leaf_size": list(leaf), "viewport_sizes": [list(b) for b in bounds]})
        for child in node.get("$146", []) or []:
            walk(child, bounds)

    for fragment in book.fragments.get_all(ftype="$259"):
        for node in fragment.value.get("$146", []) or []:
            walk(node)
    if not records:
        raise AssertionError("no page frames were audited")
    return records


def build_probe(source, cover, output_dir, title="Black fold preview diagnostic", quality=85,
                profile="classic", uniform_geometry=False):
    from tools.kfx_native_spike import _bootstrap_kfxlib, CollectingLog, extract_page_groups
    _bootstrap_kfxlib(str(ROOT / "modules"))
    from kfxlib import YJ_Book, set_logger
    from maic._image_pipeline import _resize_method, pad_to_even, page_render_canvas
    from maic._kfx_native import build_kfx_from_dir
    from maic._page_groups import _pages_from_file

    if output_dir.exists():
        raise FileExistsError(f"refusing to overwrite {output_dir}")
    raw, cover_raw = source.read_bytes(), cover.read_bytes()
    with Image.open(io.BytesIO(raw)) as im:
        original_size = im.size
        image = im.convert("L")
    if image.width <= image.height:
        raise ValueError("a complete landscape spread is required")
    canvas = page_render_canvas((1400, 1920))
    # This is exactly the native automatic spread's common pre-split resize.
    whole = pad_to_even(image.resize(
        (round(image.width * canvas[1] / image.height), canvas[1]),
        _resize_method(image, canvas)))
    half_size = (whole.width // 2, whole.height)
    if profile not in {"classic", "low-visibility"}:
        raise ValueError("unknown diagnostic profile")
    variants = (LOW_VISIBILITY_VARIANTS if profile == "low-visibility" else
                tuple((key, label, "block", band, coverage, shade)
                      for key, label, band, coverage, shade in VARIANTS))
    output_dir.mkdir(parents=True)
    staging = output_dir / "source"
    staging.mkdir()
    (staging / "cover.jpg").write_bytes(cover_raw)
    # A normal portrait page also anchors the same native viewport styles as
    # a real volume. Its presence makes the first test start on even parity.
    intro = Image.new("L", half_size if uniform_geometry else canvas, 255)
    draw = ImageDraw.Draw(intro)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 38)
    except OSError:
        font = ImageFont.load_default()
    lines = [title, "", "Проверка кнопки двойного разворота",
        "Откройте варианты 00–06 через оглавление.",
        "Проверьте кнопку на ОБЕИХ половинах.",
        "Запишите номера, где кнопка появилась.", "",
        f"Каждая половина: {half_size[0]} × {half_size[1]} px.",
        "Пропорции исходника сохранены.",
        "Нет обрезки, растягивания или полей в развороте.",
        "Надписей поверх рисунка нет.", "",
        ("00 — проверенный пунктир, остальные — новые варианты."
         if profile == "low-visibility" else
         "00 — без сигнала; 01 — старый слабый сигнал."),
        "06 — намеренно заметный контроль краёв.",
        "06 НЕ предназначен для обычной конвертации."]
    for i, line in enumerate(lines):
        draw.text((60, 80 + 70 * i), line, fill=0, font=font)
    intro_dir = staging / "00-instructions"
    intro_dir.mkdir()
    intro.save(intro_dir / "page.png")
    bookmarks = [{"relPath": "00-instructions/page.png", "name": "Инструкция"}]
    manifest = {"source": str(source), "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source_size": list(original_size), "whole_render_size": list(whole.size),
        "half_size": list(half_size), "crop": False, "stretch": False,
        "spread_padding": False, "jpeg_quality": quality,
        "profile": profile, "uniform_content_geometry": uniform_geometry,
        "pipeline": "maic._kfx_native.build_kfx_from_dir", "variants": []}
    for number, (key, label, kind, band, coverage, shade) in enumerate(variants):
        directory = f"{number + 1:02d}-{key}"
        folder = staging / directory
        folder.mkdir()
        if not band:
            variant = whole
        elif kind == "block":
            variant = signal_variant(whole, band, coverage, shade)
        elif kind == "edge":
            variant = edge_witness_variant(whole)
        else:
            variant = fine_signal_variant(whole, band, coverage, shade, kind)
        assert variant.size == whole.size
        variant.save(folder / "spread.png")
        bookmarks.append({"relPath": f"{directory}/spread.png", "name": label})
        manifest["variants"].append({"key": key, "label": label,
            "first_page_index": 2 + 2 * number, "band": band,
            "coverage": coverage, "shade": shade, "kind": kind})
    logs = []
    log = CollectingLog()
    set_logger(log)
    output = output_dir / ("Berserk-19-black-fold-low-visibility.kfx"
                           if profile == "low-visibility" else
                           "Berserk-19-black-fold-native-pipeline.kfx")
    build_kfx_from_dir(
        str(staging), str(output), title=title, authors=["MAiC device diagnostic"],
        language="ru", reading_direction="rtl", cde_type="PDOC", thumbnails="full",
        device_canvas=canvas, resize=True, stretch=False, no_padding=uniform_geometry,
        quality=quality, grayscale=True, page_format="jpg", mozjpeg=False,
        split_spreads=True, rotate_spreads=False, spread_preview_mode=0,
        crop=False, margin_pct=0.0, watermarks=False, page_numbers=False,
        manga_upscale=0, scan_cleanup=False, facing_pages=True, page_list=True,
        excluded=[], bookmarks=bookmarks, nocrop=[], watermark_matches=[],
        custom_crops={}, custom_splits={}, edit_ops={}, extra_margin={}, log_fn=logs.append,
    )
    book = YJ_Book(str(output))
    book.decode_book()
    groups, toc, _ = extract_page_groups(book)
    expected_shapes = [1, 1] + [2] * len(variants)
    assert list(map(len, groups)) == expected_shapes
    assert all((p["width"], p["height"]) == half_size for g in groups[2:] for p in g)
    assert [g["label"] for g in manifest["variants"]] == [label for _, label in toc[1:]]
    # The no-signal case must be bit-for-bit what the unmodified ORIGINAL
    # pipeline produces from the full-resolution source, not just look similar.
    if profile == "classic":
        control = _pages_from_file(str(source), source.name, canvas=canvas, resize=True,
            grayscale=True, page_format="jpg", quality=quality, spread_preview_mode=0)
        assert [p["data"] for p in control] == [p["data"] for p in groups[2]]
    else:
        control_path = output_dir / "known-positive-control.png"
        signal_variant(whole, 4, 10, 32).save(control_path)
        control = _pages_from_file(str(control_path), control_path.name,
            canvas=canvas, resize=True, grayscale=True, page_format="jpg",
            quality=quality, spread_preview_mode=0)
        assert [p["data"] for p in control] == [p["data"] for p in groups[2]]
    if uniform_geometry:
        assert all((p["width"], p["height"]) == half_size
                   for group in groups[1:] for p in group)
    page_boxes = audit_declared_page_boxes(book, half_size)
    assert source.read_bytes() == raw and cover.read_bytes() == cover_raw
    if log.errors:
        raise RuntimeError("KFX errors: " + "; ".join(log.errors))
    manifest["output"] = str(output)
    manifest["verification"] = {"group_shapes": expected_shapes,
        "all_halves_keep_size": True, "control_matches_original_pipeline_byte_exact": True,
        "control_reference": ("full-resolution untouched source" if profile == "classic"
                              else "known-positive 32/4px/10% control"),
        "declared_page_boxes": page_boxes,
        "source_unchanged": True, "kfx_errors": log.errors, "device_results": "pending"}
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "conversion.log").write_text("\n".join(logs), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--cover", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--title", default="Black fold preview diagnostic")
    parser.add_argument("--profile", choices=("classic", "low-visibility"), default="classic")
    parser.add_argument("--uniform-geometry", action="store_true")
    args = parser.parse_args()
    result = build_probe(args.source.resolve(), args.cover.resolve(),
                         args.output_dir.resolve(), args.title,
                         profile=args.profile, uniform_geometry=args.uniform_geometry)
    verification = dict(result["verification"])
    verification["declared_page_boxes"] = len(verification["declared_page_boxes"])
    print(json.dumps({"output": result["output"], "half_size": result["half_size"],
                      "verification": verification}, ensure_ascii=False, indent=2))
