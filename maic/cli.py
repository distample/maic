"""Native MAiC conversion without a server, browser or KCC."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET

FORMATS = {"epub": ("epub",), "mobi": ("mobi",), "kfx": ("kfx",), "kfx+mobi": ("kfx", "mobi")}
BOOLEAN = (
    "manga_mode", "force_color", "force_png", "mozjpeg", "hq", "no_rotate",
    "kfx_no_padding", "maic_crop", "maic_watermarks", "maic_page_numbers",
    "scan_cleanup", "facing_pages", "no_processing",
)
ORDINAL = {
    "manga_upscale": {"off": 0, "fast": 1, "exact": 2},
    "spread_preview_mode": {"off": 0, "auto": 1, "always": 2},
}
CHOICES = {
    "borders_color": ("none", "white", "black"),
    "kindle_doc_type": ("auto", "pdoc", "ebok"),
    "cleanup_method": ("white", "inpaint", "lama"),
}
NUMERIC = {
    "jpeg_quality": int, "maic_margin_pct": float, "custom_width": int,
    "custom_height": int, "cleanup_padding": int,
}
STRINGS = ("profile", "title", "author", "vol_prefix")
SETTINGS = set(BOOLEAN) | set(ORDINAL) | set(CHOICES) | set(NUMERIC) | set(STRINGS)
EXTRA = {"excluded_files", "per_source_crop"}
ENGINE = {
    "kfx+mobi": "_run_native_dir_to_kfx_mobi", "kfx": "_run_native_dir_to_kfx",
    "mobi": "_run_native_dir_to_mobi", "epub": "_run_native_dir_to_epub",
}

def slug(key):
    return key.replace("_", "-")

def read_object(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} must contain an object")
    return value

def make_parser():
    p = argparse.ArgumentParser(prog="maic")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("profiles", help="list native device profiles")
    c = sub.add_parser("convert", help="run the native converter")
    c.add_argument("sources", nargs="+", type=Path, help="image folders; nested CBZ/ZIP chapters supported by MAiC")
    c.add_argument("-o", "--output", type=Path,
                   help="alternate destination; default: each source folder's parent")
    c.add_argument("--replace", action="store_true",
                   help="also allow replacement with explicit --output (default destinations already allow it)")
    c.add_argument("-f", "--format", choices=FORMATS, default="kfx+mobi")
    c.add_argument("--config", type=Path, help="native settings JSON; explicit flags override the file")
    c.add_argument("--sidecar", type=Path, help="override the auto-discovered sidecar for one source")
    c.add_argument("--chapter-names", type=Path, help="override chapter_names.json for one source")
    c.add_argument("--no-chapter-names", action="store_true", help="use sidecar/ComicInfo/folder TOC only")
    c.add_argument("--exclude", action="append", default=[], help="additional relative image path to omit")
    c.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto",
                   help="auto uses CUDA when available; cuda fails if unavailable")
    c.add_argument("--dry-run", action="store_true", help="validate inputs and print the plan without generating files")
    for key in BOOLEAN:
        if key.startswith("no_"):
            g = c.add_mutually_exclusive_group()
            g.add_argument("--" + slug(key), dest=key, action="store_true", default=None)
            g.add_argument("--" + slug(key[3:]), dest=key, action="store_false", default=None)
        else:
            c.add_argument("--" + slug(key), action=argparse.BooleanOptionalAction, default=None)
    for key, values in ORDINAL.items():
        c.add_argument("--" + slug(key), choices=values)
    for key, values in CHOICES.items():
        c.add_argument("--" + slug(key), choices=values)
    for key, cast in NUMERIC.items():
        c.add_argument("--" + slug(key), type=cast)
    for key in STRINGS:
        c.add_argument("--" + slug(key))
    return p

def payload_for(a):
    from .convert_validation import validate_convert_start_payload
    from ._device_profiles import NATIVE_ORDER
    opts = read_object(a.config) if a.config else {}
    if unknown := set(opts) - SETTINGS - EXTRA:
        raise ValueError("Unsupported or non-native setting(s): " + ", ".join(sorted(unknown)))
    for k in SETTINGS:
        v = getattr(a, k, None)
        if v is not None:
            opts[k] = ORDINAL[k][v] if k in ORDINAL else v
        elif k in ORDINAL and isinstance(opts.get(k), str):
            if opts[k] not in ORDINAL[k]:
                raise ValueError(f"Invalid {k}: {opts[k]}")
            opts[k] = ORDINAL[k][opts[k]]
    for key in BOOLEAN:
        if key in opts and not isinstance(opts[key], bool):
            raise ValueError(f"{key} must be true or false")
    for k, values in CHOICES.items():
        if k in opts and opts[k] not in values:
            raise ValueError(f"Invalid {k}: {opts[k]}")
    for k in STRINGS:
        if k in opts and not isinstance(opts[k], str):
            raise ValueError(f"{k} must be a string")
    for k, t in NUMERIC.items():
        if k in opts and (isinstance(opts[k], bool) or not isinstance(opts[k], (t,) if t is int else (int, float))):
            raise ValueError(f"{k} has the wrong numeric type")
    for k, v in ORDINAL.items():
        if k in opts and (type(opts[k]) is not int or opts[k] not in v.values()):
            raise ValueError(f"Invalid {k}: {opts[k]}")
    if "maic_margin_pct" in opts and not math.isfinite(opts["maic_margin_pct"]):
        raise ValueError("maic_margin_pct must be finite")
    if a.format.startswith("kfx") and (opts.get("hq") or opts.get("mozjpeg")):
        raise ValueError("HQ and mozJPEG are disabled for native KFX formats")
    if opts.get("force_png") and opts.get("mozjpeg"):
        raise ValueError("You cannot enable PNG and mozJPEG together")
    if "spread_preview_mode" in opts and a.format not in ("kfx", "kfx+mobi"):
        raise ValueError("Spread preview correction is a native KFX option")
    w, h = opts.get("custom_width", 0), opts.get("custom_height", 0)
    profile = opts.get("profile", "").upper()
    if profile and profile not in (*NATIVE_ORDER, "OTHER"):
        raise ValueError(f"Unknown native profile: {profile}")
    if bool(w) != bool(h) or (w and profile not in ("", "OTHER")) or (profile == "OTHER" and not (w and h)):
        raise ValueError("Use both custom dimensions with no profile or with OTHER")
    good, why = validate_convert_start_payload(opts)
    if not good:
        raise ValueError(why)
    opts["excluded_files"] = list(dict.fromkeys(opts.get("excluded_files", []) + a.exclude))
    return opts

def chapter_bookmarks(source, chapters, bookmarks, excluded):
    from ._native_source import walk_source, normalize_rel, rel_variants
    m = re.search(r"[-_ ](\d+)$", source.name)
    volume = int(m.group(1)) if m else None
    if volume is None:
        try:
            volume = int(ET.parse(source / "ComicInfo.xml").findtext("Volume", ""))
        except (OSError, ValueError, ET.ParseError):
            pass
    names = {}
    for entry in chapters:
        v, n, title = entry["volume"], entry["number"], str(entry["title"]).strip()
        if title and (volume is None or v in (volume, None)):
            names.setdefault(n, set()).add(title)
    if not names:
        return list(bookmarks), 0
    scan = walk_source(str(source), excluded=excluded)
    pages = scan.get("pages", [])
    anchors = {
        k for bm in bookmarks for k in rel_variants(str(bm.get("relPath", "")), source.name)
    }
    existing_chapters = {page.get("chapter") for page in pages if normalize_rel(page["rel"]) in anchors}
    result = list(bookmarks)
    for c in scan.get("chapters", []):
        m = re.search(r"(?:chapter|ch\.?)\s*[-# ]*(\d+(?:\.\d+)?)\s*$", c["name"], re.I)
        if not m or c["rel"] in existing_chapters:
            continue
        candidates = names.get(float(m.group(1)), set())
        if len(candidates) == 1:
            rel = pages[c["first_page"]]["rel"]
            result.append({"relPath": rel, "name": next(iter(candidates))})
    return result, len(result) - len(bookmarks)

def curves_for(side, configured, exclusions):
    crop = configured or {}
    return {
        "excluded": list(dict.fromkeys([*side.get("excluded", ()), *exclusions])),
        "nocrop": list(dict.fromkeys([*crop.get("no-crop", side.get("no-crop", ())), *side.get("auto-no-crop", ())])),
        "custom_crops": crop.get("custom-crop", side.get("custom-crop")) or {},
        "custom_splits": crop.get("custom-split", side.get("custom-split")) or {},
        "edit_ops": side.get("edit-ops") or {},
        "extra_margin": crop.get("extra-margin", side.get("extra-margin")) or {},
        "watermark_matches": side.get("watermark-matches", []) if side.get("_watermark-matches-saved") else None,
    }

def output_stamp(path):
    """Inspect a destination without following a symlink."""
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    if path.is_symlink() or not path.is_file():
        raise FileExistsError(f"Destination is not a regular file: {path}")
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def is_native_book(path, suffix):
    if not path.is_file() or path.stat().st_size < 80:
        return False
    with path.open("rb") as f:
        header = f.read(80)
    if suffix == ".kfx":
        return header[:4] == b"CONT"
    if suffix == ".mobi":
        return header[60:68] == b"BOOKMOBI"
    if suffix == ".epub":
        return header[:4] == b"PK\x03\x04"
    return False


def publish_books(staged, targets, stamps):
    """Install a verified set; retain previous editions and roll back on error."""
    pairs = list(zip(staged, targets, stamps, strict=True))
    if not pairs or not all(is_native_book(src, dest.suffix) for src, dest, _ in pairs):
        raise RuntimeError("Native converter did not produce every valid output")
    if any(output_stamp(dest) != before for _, dest, before in pairs):
        raise FileExistsError("A destination changed during conversion; no outputs replaced")
    backup = None
    if any(before is not None for _, _, before in pairs):
        backup = Path(tempfile.mkdtemp(prefix=".maic-backup-", dir=targets[0].parent))
        for _, dest, before in pairs:
            if before is not None:
                shutil.copy2(dest, backup / dest.name)
        print(f"Previous files backed up in {backup}", file=sys.stderr, flush=True)
    published = []
    try:
        for src, dest, before in pairs:
            if output_stamp(dest) != before:
                raise FileExistsError(f"Destination changed during publish: {dest}")
            if before is None:
                # Atomic no-clobber on the same filesystem.
                if os.name == "nt":
                    src.rename(dest)
                else:
                    os.link(src, dest)
            else:
                src.replace(dest)
            published.append((src, dest, before))
    except BaseException as exc:
        failures = []
        for src, dest, before in reversed(published):
            try:
                if before is None:
                    dest.unlink()
                else:
                    rollback = src.with_name(src.name + ".restore")
                    shutil.copy2(backup / dest.name, rollback)
                    rollback.replace(dest)
            except OSError as rollback_exc:
                failures.append(f"{dest}: {rollback_exc}")
        if failures:
            raise RuntimeError(f"Publish failed; rollback incomplete: {'; '.join(failures)}. Backup: {backup}") from exc
        raise


def run(a):
    if a.device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    from . import routes_convert as n
    from . import chapter_names as cn
    from ._native_source import walk_source
    from .sidecar import get_sidecar_path, load_sidecar, save_sidecar
    opts = payload_for(a)
    srcs = [s.resolve(strict=True) for s in a.sources]
    explicit_output = a.output.resolve() if a.output is not None else None
    allow_replace = explicit_output is None or a.replace
    planned_paths = set()
    if (a.sidecar or a.chapter_names) and len(srcs) != 1:
        raise ValueError("Explicit sidecar/chapter-names paths require a single source")
    if a.chapter_names and a.no_chapter_names:
        raise ValueError("--chapter-names and --no-chapter-names conflict")
    plans = []
    for s in srcs:
        out = explicit_output if explicit_output is not None else s.parent
        if any(out.is_relative_to(source) for source in srcs):
            raise ValueError("Output cannot be inside an input volume")
        if why := n._native_source_blocker(str(s), opts):
            raise ValueError(f"{s.name}: {why}; use an image folder, not a top-level archive")
        if not walk_source(str(s)).get("pages"):
            raise ValueError(f"{s.name}: no readable story pages")
        sc = a.sidecar or Path(get_sidecar_path(str(s)))
        ch = a.chapter_names or Path(cn.get_chapter_names_path(str(s)))
        if a.sidecar or sc.is_file():
            read_object(sc)
        if not a.no_chapter_names and (a.chapter_names or ch.is_file()):
            raw = read_object(ch)
            if not isinstance(raw.get("volumes"), list):
                raise ValueError(f"{ch.name}: volumes must be an array")
        targets = [out / f"{s.name}.{ext}" for ext in FORMATS[a.format]]
        keys = {os.path.normcase(str(p)) for p in targets}
        if keys & planned_paths:
            raise ValueError(f"Conflicting output paths for {s.name}")
        planned_paths.update(keys)
        stamps = [output_stamp(p) for p in targets]
        if not allow_replace and any(stamp is not None for stamp in stamps):
            raise FileExistsError(f"Would overwrite output for {s.name}; use --replace to opt in")
        plans.append((s, sc, ch, targets, stamps))
    if a.dry_run:
        print(json.dumps({"format": a.format, "settings": opts, "volumes": [
            {"source": str(s), "sidecar": str(sc) if sc.is_file() else None,
             "chapter_names": str(ch) if ch.is_file() and not a.no_chapter_names else None,
             "outputs": [str(p) for p in targets],
             "would_replace": [str(p) for p, stamp in zip(targets, stamps) if stamp is not None]}
             for s, sc, ch, targets, stamps in plans
        ]}, ensure_ascii=False, indent=2))
        return 0
    ml_active = not opts.get("no_processing") and bool(opts.get("scan_cleanup") or opts.get("manga_upscale") or opts.get("maic_watermarks") and opts.get("cleanup_method", "lama") == "lama")
    if ml_active or a.device == "cuda":
        import torch
        cuda = a.device != "cpu" and torch.cuda.is_available()
        if a.device == "cuda" and not cuda:
            raise RuntimeError(f"CUDA requested but unavailable to PyTorch {torch.__version__}")
        print(f"Neural processing device: {'CUDA ' + torch.cuda.get_device_name(0) if cuda else 'CPU'} ({torch.__version__})", file=sys.stderr)
    if not opts.get("no_processing") and opts.get("manga_upscale") == 2:
        from .manga_upscale import MANGA_ORA_MODEL, ensure_model_file
        ensure_model_file(MANGA_ORA_MODEL)
    engine = getattr(n, ENGINE[a.format])
    for s, sc, ch, targets, stamps in plans:
        out = targets[0].parent
        out.mkdir(parents=True, exist_ok=True)
        crop = opts.get("per_source_crop", {}).get(str(s), opts.get("per_source_crop", {}).get(s.name, {}))
        with tempfile.TemporaryDirectory(prefix=".maic-stage-", dir=out) as tmp:
            job = Path(tmp)
            staged = job / s.name
            shutil.copytree(s, staged)
            if sc.is_file():
                shutil.copy2(sc, get_sidecar_path(str(staged)))
            side = load_sidecar(str(staged), auto_migrate=False)
            rules = curves_for(side, crop, opts["excluded_files"])
            if not a.no_chapter_names and ch.is_file():
                bookmarks, added = chapter_bookmarks(
                    staged, cn.flatten_volumes(read_object(ch)["volumes"]),
                    side.get("bookmarks", []), rules["excluded"])
                if added:
                    ok, _, _ = save_sidecar(str(staged), bookmarks=bookmarks)
                    if not ok:
                        raise OSError("Could not apply chapter names to staged sidecar")
                print(f"{s.name}: chapter_names.json: {added} added, {len(side.get('bookmarks', []))} preserved", file=sys.stderr)
            title, author = n._resolve_convert_title_author(opts, str(staged))
            local_outputs = [job / p.name for p in targets]
            rc, detail = engine(str(staged), *map(str, local_outputs), payload=opts, title=title, author=author,
                                **rules, log_fn=lambda line: print(line, file=sys.stderr, flush=True))
            if rc:
                raise RuntimeError(detail or "Native converter failed")
            publish_books(local_outputs, targets, stamps)
            for p in targets:
                print(p, flush=True)
    return 0

def main(argv=None):
    p = make_parser()
    a = p.parse_args(argv)
    try:
        if a.cmd == "profiles":
            from ._device_profiles import NATIVE_ORDER
            print("\n".join((*NATIVE_ORDER, "OTHER (requires --custom-width and --custom-height)")))
            return 0
        return run(a)
    except KeyboardInterrupt:
        print("Conversion cancelled", file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        print(f"maic: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
