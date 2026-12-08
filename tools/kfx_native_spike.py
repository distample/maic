"""Differential harness for the native KFX generator (SPIKE).

Takes a known-good MAiC KFX (the Kindle Previewer pipeline's output), pulls the
page images, spread grouping and TOC straight back out of it, regenerates the
book with ``maic._kfx_native`` -- no Previewer involved -- and reports every
difference between the two.

    python tools/kfx_native_spike.py <reference.kfx> [-o <out.kfx>]
    python tools/kfx_native_spike.py --from-dir <source-folder> [-o <out.kfx>]
    python tools/kfx_native_spike.py --compare <a.kfx> <b.kfx>

The second form is the product path this is aiming at: source images straight
to KFX, no EPUB, no KPF, no Previewer.  The third diffs two finished books by
page list, split points and TOC -- the check that says whether a native build
agrees with the KCC one about what the pages are.

The reference supplies the input, so the loop needs no source EPUB and no
external tooling.  Three things get checked:

1. does kfxlib accept the generated file (it is re-decoded from disk),
2. does it carry the same fragment inventory as the reference,
3. does each fragment type use the same field set.

A clean run is necessary, not sufficient: only a physical Kindle proves
rendering.
"""

import argparse
import collections
import os
import sys
import types

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _bootstrap_kfxlib(kfxlib_parent):
    """Make the bundled kfxlib importable outside calibre."""
    if kfxlib_parent and kfxlib_parent not in sys.path:
        sys.path.insert(0, kfxlib_parent)

    if "calibre.utils.config_base" not in sys.modules:
        calibre = sys.modules.get("calibre") or types.ModuleType("calibre")
        utils = sys.modules.get("calibre.utils") or types.ModuleType("calibre.utils")
        cfg = types.ModuleType("calibre.utils.config_base")
        cfg.tweaks = {}
        utils.config_base = cfg
        calibre.utils = utils
        sys.modules["calibre"] = calibre
        sys.modules["calibre.utils"] = utils
        sys.modules["calibre.utils.config_base"] = cfg

    try:
        import pypdf  # noqa: F401
    except ImportError:
        # Only reached through the KPF code path, which this spike never uses.
        sys.modules.setdefault("pypdf", types.ModuleType("pypdf"))


class CollectingLog:
    """kfxlib logger that records instead of printing, so we can diff runs."""

    def __init__(self, echo=False):
        self.echo = echo
        self.errors = []
        self.warnings = []
        self.infos = []

    def info(self, msg):
        self.infos.append(str(msg))
        if self.echo:
            print("   info: %s" % msg)

    def warning(self, msg):
        self.warnings.append(str(msg))
        if self.echo:
            print("   warn: %s" % msg)

    def error(self, msg):
        self.errors.append(str(msg))
        if self.echo:
            print("   ERROR: %s" % msg)

    def debug(self, msg):
        pass


# -- Reading the reference --------------------------------------------------

def _first_entity(node):
    """Depth-first search for the $175 image reference under a layout node."""
    if not hasattr(node, "get"):
        return None
    eid = node.get("$175")
    if eid is not None:
        return eid
    for child in (node.get("$146") or []):
        found = _first_entity(child)
        if found is not None:
            return found
    return None


def _node_pids(node, out):
    if not hasattr(node, "get"):
        return
    pid = node.get("$155")
    if isinstance(pid, int):
        out.add(pid)
    for child in (node.get("$146") or []):
        _node_pids(child, out)


def extract_page_groups(book):
    """Recover (page_groups, toc_entries, metadata) from a decoded book."""
    sections = {}
    layouts = {}
    entities = {}
    resources = {}
    for frag in book.fragments:
        ftype = str(frag.ftype)
        if ftype == "$260":
            sections[str(frag.fid)] = frag
        elif ftype == "$259":
            layouts[str(frag.fid)] = frag
        elif ftype == "$164":
            entities[str(frag.fid)] = frag
        elif ftype == "$417":
            resources[str(frag.fid)] = frag

    order = []
    for frag_id in ("$538", "$258"):
        frag = book.fragments.get(frag_id, first=True)
        if frag is None:
            continue
        for entry in frag.value.get("$169", []) or []:
            for sid in entry.get("$170", []) or []:
                if str(sid) not in order:
                    order.append(str(sid))
        if order:
            break

    page_groups = []
    # Pids resolve to a page of the book, not to the section holding it: a
    # facing pair is one section and two numbered pages, and a chapter can open
    # on either.  This is the keying build_native_kfx_book reads back.
    pid_to_page = {}

    for sid in order:
        section = sections.get(sid)
        if section is None:
            continue
        items = section.value.get("$141", []) or []
        if not items:
            continue
        layout = layouts.get(str(items[0].get("$176", "") or ""))
        if layout is None:
            continue

        section_pids = set()
        for item in items:
            _node_pids(item, section_pids)

        group, page_pids = [], []
        for node in (layout.value.get("$146", []) or []):
            pids = set()
            _node_pids(node, pids)
            eid = _first_entity(node)
            entity = entities.get(str(eid)) if eid is not None else None
            resource = (resources.get(str(entity.value.get("$165", "") or ""))
                        if entity is not None else None)
            if resource is None:
                # Not a page of its own; whatever it addresses belongs to the
                # page the section opens with.
                section_pids |= pids
                continue
            group.append({
                "data": bytes(resource.value),
                "width": int(entity.value.get("$422") or 0),
                "height": int(entity.value.get("$423") or 0),
            })
            page_pids.append(pids)

        if not group:
            continue
        first_page = sum(len(pages) for pages in page_groups)
        for pid in section_pids:
            pid_to_page.setdefault(pid, first_page)
        for offset, pids in enumerate(page_pids):
            for pid in pids:
                pid_to_page[pid] = first_page + offset
        page_groups.append(group)

    toc_entries = []
    for frag in book.fragments.get_all(ftype="$391"):
        value = getattr(frag, "value", None)
        if not hasattr(value, "get") or str(value.get("$235", "")) != "$212":
            continue
        for entry in (value.get("$247", []) or []):
            data = entry.value if hasattr(entry, "value") and hasattr(entry, "annotations") else entry
            if not hasattr(data, "get"):
                continue
            target = data.get("$246")
            label = data.get("$241")
            if not hasattr(target, "get") or not hasattr(label, "get"):
                continue
            page_index = pid_to_page.get(target.get("$155"))
            if page_index is None:
                continue
            toc_entries.append((page_index, str(label.get("$244", "") or "")))

    meta = book.get_yj_metadata_from_book()
    return page_groups, toc_entries, meta


# -- Comparison -------------------------------------------------------------

def fragment_census(book):
    return collections.Counter(str(f.ftype) for f in book.fragments)


def field_sets(book):
    """Top-level field names used by each fragment type."""
    out = collections.defaultdict(set)
    for frag in book.fragments:
        value = frag.value
        if hasattr(value, "keys"):
            out[str(frag.ftype)].update(str(k) for k in value.keys())
        elif isinstance(value, list):
            for item in value:
                if hasattr(item, "keys"):
                    out[str(frag.ftype)].update(str(k) for k in item.keys())
    return out


def print_census_diff(ref, native):
    ref_c, nat_c = fragment_census(ref), fragment_census(native)
    keys = sorted(set(ref_c) | set(nat_c), key=lambda k: (len(k), k))
    print("\n  fragment       reference   native   delta")
    print("  " + "-" * 44)
    mismatched = 0
    for key in keys:
        a, b = ref_c.get(key, 0), nat_c.get(key, 0)
        flag = "" if a == b else "  <-- differs"
        if a != b:
            mismatched += 1
        print("  %-14s %9d %8d %7s%s" % (key, a, b, b - a, flag))
    return mismatched


def print_field_diff(ref, native):
    ref_f, nat_f = field_sets(ref), field_sets(native)
    issues = 0
    for key in sorted(set(ref_f) | set(nat_f), key=lambda k: (len(k), k)):
        missing = ref_f.get(key, set()) - nat_f.get(key, set())
        extra = nat_f.get(key, set()) - ref_f.get(key, set())
        if not (missing or extra):
            continue
        issues += 1
        print("  %s" % key)
        if missing:
            print("      missing in native: %s" % ", ".join(sorted(missing)))
        if extra:
            print("      only in native:    %s" % ", ".join(sorted(extra)))
    if not issues:
        print("  (identical field sets for every shared fragment type)")
    return issues


def run_from_dir(args):
    """Build straight from a source folder, through the real driver.

    This used to sort one flat folder of JPEGs by filename.  It now calls
    ``build_kfx_from_dir``, so what the harness checks is what the product
    would produce: chapter folders, natural order, the root cover, ComicInfo
    metadata and the sidecar's bookmark anchors.
    """
    from kfxlib import set_logger  # type: ignore[import-not-found]
    from maic._kfx_native import build_kfx_from_dir

    print("== building from source folder: %s" % args.from_dir)
    set_logger(CollectingLog(echo=args.verbose))
    out_path = args.output or os.path.join(args.from_dir, "native.kfx")
    # A profile name ("KPW12") resolves through KCC's table, the same one the
    # app's device picker reads; WxH is the escape hatch.
    if "x" in args.device.lower() and args.device[0].isdigit():
        width, _, height = args.device.lower().partition("x")
        canvas = (int(width), int(height))
    else:
        canvas = args.device
    build_kfx_from_dir(
        args.from_dir,
        out_path,
        title=args.title,
        authors=[args.author] if args.author else None,
        reading_direction=args.reading_direction,
        thumbnails=not args.no_thumbnails,
        thumbnail_pad=args.thumb_pad,
        device_canvas=canvas,
        hq=args.hq,
        resize=args.resize,
        no_padding=args.no_padding,
        split_spreads=not args.no_split,
        crop=not args.no_crop,
        margin_pct=args.margin,
        page_numbers=args.page_numbers,
        log_fn=lambda msg: print("   %s" % msg),
    )

    from kfxlib import YJ_Book  # type: ignore[import-not-found]
    check_log = CollectingLog(echo=args.verbose)
    set_logger(check_log)
    print("\n== re-decoding the generated file")
    ok = True
    try:
        roundtrip = YJ_Book(out_path)
        roundtrip.decode_book()
        print("   decoded: %d fragments" % len(roundtrip.fragments))
    except Exception as exc:
        ok = False
        print("   DECODE FAILED: %r" % exc)
    for msg in dict.fromkeys(check_log.errors):
        ok = False
        print("   ERROR: %s" % msg)
    for msg in list(dict.fromkeys(check_log.warnings))[:10]:
        print("   warn:  %s" % msg)

    print("\n   Structural only. Rendering is unproven until it is sideloaded.")
    return 0 if ok else 1


def _page_report(name, path, verbose=False):
    from kfxlib import set_logger, YJ_Book  # type: ignore[import-not-found]

    set_logger(CollectingLog(echo=verbose))
    book = YJ_Book(path)
    book.decode_book()
    groups, toc, meta = extract_page_groups(book)

    spreads = [i for i, g in enumerate(groups) if len(g) == 2]
    sizes = collections.Counter(
        (p["width"], p["height"]) for g in groups for p in g)
    print("\n== %s: %s" % (name, os.path.basename(path)))
    print("   title    : %s" % getattr(meta, "title", None))
    print("   authors  : %s" % (getattr(meta, "authors", None),))
    print("   sections : %d  (%d images)" % (len(groups), sum(len(g) for g in groups)))
    print("   spreads  : %d %s" % (len(spreads), spreads[:12]))
    print("   sizes    : %s" % sizes.most_common(6))
    for page_index, label in toc:
        print("   toc page %4d : %s" % (page_index + 1, label))
    return groups, toc


def run_compare(args):
    """Diff two finished books by page list, for the KCC-vs-native check.

    Splitting a spread does not add a section -- both halves live in the one
    section the source page produced -- and it adds the same page to both
    books, so the section count and the TOC positions have to match between
    the two paths whatever the splitter did.
    Where they differ, the walk disagrees about which files are pages.
    """
    left_groups, left_toc = _page_report("A", args.compare[0], args.verbose)
    right_groups, right_toc = _page_report("B", args.compare[1], args.verbose)

    print("\n== comparison")
    issues = []
    if len(left_groups) != len(right_groups):
        issues.append("section count: %d vs %d"
                      % (len(left_groups), len(right_groups)))
    left_spreads = [i for i, g in enumerate(left_groups) if len(g) == 2]
    right_spreads = [i for i, g in enumerate(right_groups) if len(g) == 2]
    if left_spreads != right_spreads:
        only_left = sorted(set(left_spreads) - set(right_spreads))
        only_right = sorted(set(right_spreads) - set(left_spreads))
        issues.append("split points differ: only in A %s / only in B %s"
                      % (only_left[:20], only_right[:20]))
    if left_toc != right_toc:
        issues.append("TOC differs:\n      A %s\n      B %s" % (left_toc, right_toc))

    for issue in issues:
        print("   MISMATCH %s" % issue)
    if not issues:
        print("   identical page lists, split points and TOC")
    return 1 if issues else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reference", nargs="?",
                        help="known-good KFX produced by the KPR pipeline")
    parser.add_argument("--compare", nargs=2, metavar=("A", "B"),
                        help="diff two finished KFX files by page list and TOC")
    parser.add_argument("--from-dir", help="build from a source folder instead")
    parser.add_argument("--title", help="book title, --from-dir only (else ComicInfo.xml)")
    parser.add_argument("--author", help="book author, --from-dir only (else ComicInfo.xml)")
    parser.add_argument("--reading-direction", choices=("rtl", "ltr"),
                        help="page-turn direction, --from-dir only")
    parser.add_argument("--device", default="KPW12",
                        help="device profile name (KPW12, KS3, KO...) or a raw WxH; "
                             "spreads are cut against it [default: KPW12]")
    parser.add_argument("--hq", action="store_true",
                        help="render at 1.5x the panel, as KCC's -q does")
    parser.add_argument("--resize", action="store_true",
                        help="also size every page to the device canvas, as KCC does")
    parser.add_argument("--no-padding", action="store_true",
                        help="with --resize, contain instead of padding out to the canvas")
    parser.add_argument("--no-split", action="store_true",
                        help="leave facing spreads as single wide pages")
    parser.add_argument("--no-crop", action="store_true",
                        help="skip MAiC's margin crop")
    parser.add_argument("--page-numbers", action="store_true",
                        help="erase printed page numbers first (slow: inpainting)")
    parser.add_argument("--margin", type=float, default=0.6,
                        help="percentage of margin the crop keeps [default: 0.6, "
                             "the app's own default]")
    parser.add_argument("-o", "--output", help="where to write the generated KFX")
    parser.add_argument("--kfxlib", default=os.environ.get("MAIC_KFXLIB_PATH", ""),
                        help="directory containing the kfxlib package")
    parser.add_argument("--no-thumbnails", action="store_true")
    parser.add_argument("--thumb-pad", choices=("none", "pages", "all"), default="none",
                        help="shape of the Page Flip previews: 'pages' pads all but "
                             "spread halves to the screen (default), 'all' pads those "
                             "too, 'none' keeps every page's own shape")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    if not args.reference and not args.from_dir and not args.compare:
        parser.error("give a reference KFX, --from-dir with a source folder, "
                     "or --compare with two KFX files")

    _bootstrap_kfxlib(args.kfxlib)

    if args.compare:
        return run_compare(args)

    if args.from_dir:
        return run_from_dir(args)

    from kfxlib import set_logger, YJ_Book  # type: ignore[import-not-found]
    from maic._kfx_native import (
        build_native_kfx_book, finalize_native_kfx_book, write_native_kfx)

    out_path = args.output or (os.path.splitext(args.reference)[0] + ".native.kfx")

    print("== reading reference: %s" % os.path.basename(args.reference))
    ref_log = CollectingLog(echo=args.verbose)
    set_logger(ref_log)
    reference = YJ_Book(args.reference)
    reference.decode_book()
    page_groups, toc_entries, meta = extract_page_groups(reference)
    spreads = sum(1 for g in page_groups if len(g) == 2)
    print("   %d sections (%d spreads, %d pages), %d TOC entries"
          % (len(page_groups), spreads, sum(len(g) for g in page_groups), len(toc_entries)))
    print("   title=%r authors=%r" % (meta.title, meta.authors))

    print("\n== generating natively (no Kindle Previewer)")
    gen_log = CollectingLog(echo=args.verbose)
    set_logger(gen_log)
    native = build_native_kfx_book(
        page_groups,
        title=meta.title or "Untitled",
        authors=meta.authors,
        language=meta.language or "en",
        cde_type=meta.cde_content_type or "EBOK",
        asin=meta.asin,
        thumbnails=not args.no_thumbnails,
        toc_entries=toc_entries,
        log_fn=lambda msg: print("   %s" % msg),
    )
    finalize_native_kfx_book(native, log_fn=lambda msg: print("   %s" % msg))
    write_native_kfx(native, out_path, log_fn=lambda msg: print("   %s" % msg))
    if gen_log.errors:
        print("   kfxlib errors during generation:")
        for msg in dict.fromkeys(gen_log.errors):
            print("      %s" % msg)

    print("\n== re-decoding the generated file")
    check_log = CollectingLog(echo=args.verbose)
    set_logger(check_log)
    verdict_ok = True
    try:
        roundtrip = YJ_Book(out_path)
        roundtrip.decode_book()
        print("   decoded: %d fragments" % len(roundtrip.fragments))
    except Exception as exc:
        verdict_ok = False
        print("   DECODE FAILED: %r" % exc)
    if check_log.errors:
        verdict_ok = False
        print("   errors:")
        for msg in dict.fromkeys(check_log.errors):
            print("      %s" % msg)
    if check_log.warnings:
        print("   warnings:")
        for msg in list(dict.fromkeys(check_log.warnings))[:20]:
            print("      %s" % msg)
    if not check_log.errors and not check_log.warnings:
        print("   clean: no errors, no warnings")

    print("\n== fragment inventory vs reference")
    mismatched = print_census_diff(reference, native)

    print("\n== field sets vs reference")
    field_issues = print_field_diff(reference, native)

    print("\n== verdict")
    print("   kfxlib accepts generated file: %s" % ("yes" if verdict_ok else "NO"))
    print("   fragment types differing in count: %d" % mismatched)
    print("   fragment types differing in fields: %d" % field_issues)
    print("   output: %s" % out_path)
    print("\n   Structural only. Rendering is unproven until it is sideloaded.")
    return 0 if verdict_ok else 1


if __name__ == "__main__":
    sys.exit(main())
