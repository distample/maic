"""Tests for the native source walk that replaces KCC's directory handling.

The walk has to agree with KCC page for page: step 4 of the native-pipeline
plan validates spread splitting by converting one volume both ways and diffing
the page lists, and that comparison is only meaningful if the order, the
exclusions and the cover/credits placement match to begin with.
"""

import os
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from maic._comicinfo import read_comicinfo
from maic._native_source import (
    build_toc_entries,
    natural_key,
    rekey_toc_entries,
    walk_source,
)


def _kfxlib_available():
    """Make the bundled kfxlib importable, the way the conversion route does."""
    from maic.routes_convert import _find_kfxlib_output_dir, _install_kfxlib_calibre_shim

    output_dir = _find_kfxlib_output_dir()
    if not output_dir:
        return False
    _install_kfxlib_calibre_shim()
    # kfxlib imports pypdf, which ships vendored inside the plugin.
    for entry in (os.path.join(output_dir, "kfxlib", "calibre-plugin-modules"), output_dir):
        if os.path.isdir(entry) and entry not in sys.path:
            sys.path.insert(0, entry)
    try:
        import kfxlib  # noqa: F401
    except Exception:
        return False
    return True


def _touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"")


def _make_tree(root, layout):
    """layout: {relative dir or "": [file names]}."""
    for rel, names in layout.items():
        target = os.path.join(root, rel.replace("/", os.sep)) if rel else root
        os.makedirs(target, exist_ok=True)
        for name in names:
            _touch(os.path.join(target, name))


class NaturalKeyTests(unittest.TestCase):
    def test_decimal_chapter_sorts_after_its_integer(self):
        names = ["Chapter 10", "Chapter 3.5", "Chapter 2", "Chapter 3"]
        self.assertEqual(
            sorted(names, key=natural_key),
            ["Chapter 2", "Chapter 3", "Chapter 3.5", "Chapter 10"],
        )

    def test_zero_padded_and_bare_numbers_interleave(self):
        names = ["100.webp", "002.webp", "1.webp", "010.webp"]
        self.assertEqual(
            sorted(names, key=natural_key),
            ["1.webp", "002.webp", "010.webp", "100.webp"],
        )


class WalkSourceTests(unittest.TestCase):
    def test_pages_follow_chapter_then_file_order(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {
                "Chapter 2": ["001.webp", "002.webp"],
                "Chapter 10": ["001.webp"],
                "Chapter 1": ["001.webp", "010.webp", "002.webp"],
            })
            scan = walk_source(root)
            self.assertEqual([p["rel"] for p in scan["pages"]], [
                "Chapter 1/001.webp",
                "Chapter 1/002.webp",
                "Chapter 1/010.webp",
                "Chapter 2/001.webp",
                "Chapter 2/002.webp",
                "Chapter 10/001.webp",
            ])

    def test_root_images_come_before_chapters(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {
                "": ["000_intro.jpg"],
                "Chapter 1": ["001.webp"],
            })
            scan = walk_source(root)
            self.assertEqual(
                [p["rel"] for p in scan["pages"]],
                ["000_intro.jpg", "Chapter 1/001.webp"],
            )

    def test_non_images_are_ignored(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {
                "": ["ComicInfo.xml", "notes.txt", "vol.sidecar.json"],
                "Chapter 1": ["001.webp", "Thumbs.db"],
            })
            scan = walk_source(root)
            self.assertEqual([p["rel"] for p in scan["pages"]], ["Chapter 1/001.webp"])

    def test_zip_files_are_chapters_in_natural_order(self):
        with tempfile.TemporaryDirectory() as root:
            for archive_name, members in (
                    ("Chapter 10.zip", ["010.webp", "001.webp"]),
                    ("Chapter 2.cbz", ["002.webp", "001.webp"])):
                with zipfile.ZipFile(os.path.join(root, archive_name), "w") as archive:
                    for member in members:
                        archive.writestr(member, b"page")

            scan = walk_source(root)
            self.assertEqual([page["rel"] for page in scan["pages"]], [
                "Chapter 2/001.webp",
                "Chapter 2/002.webp",
                "Chapter 10/001.webp",
                "Chapter 10/010.webp",
            ])
            self.assertEqual(
                [(chapter["name"], chapter["first_page"]) for chapter in scan["chapters"]],
                [("Chapter 2", 0), ("Chapter 10", 2)],
            )

    def test_zip_member_paths_work_as_bookmark_and_exclusion_anchors(self):
        with tempfile.TemporaryDirectory() as root:
            with zipfile.ZipFile(os.path.join(root, "Chapter 1.zip"), "w") as archive:
                archive.writestr("001.webp", b"page")
                archive.writestr("002.webp", b"page")
            scan = walk_source(root, excluded=["Chapter 1/001.webp"])
            entries = build_toc_entries(scan, bookmarks=[
                {"relPath": "Chapter 1/001.webp", "name": "One"},
            ])
            self.assertEqual([page["rel"] for page in scan["pages"]], ["Chapter 1/002.webp"])
            self.assertEqual(entries, [(0, "One")])

    def test_root_cover_is_pulled_out_of_the_page_sequence(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {
                "": ["cover.jpg"],
                "Chapter 1": ["001.webp"],
            })
            scan = walk_source(root)
            self.assertEqual(scan["cover"]["rel"], "cover.jpg")
            self.assertEqual([p["rel"] for p in scan["pages"]], ["Chapter 1/001.webp"])

    def test_root_credits_moves_to_the_end(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {
                "": ["cover.jpg", "credits.png"],
                "Chapter 1": ["001.webp"],
                "Chapter 2": ["001.webp"],
            })
            scan = walk_source(root)
            self.assertEqual([p["rel"] for p in scan["pages"]], [
                "Chapter 1/001.webp",
                "Chapter 2/001.webp",
                "credits.png",
            ])

    def test_a_cover_inside_a_chapter_stays_a_page(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {"Chapter 1": ["cover.jpg", "001.webp"]})
            scan = walk_source(root)
            self.assertIsNone(scan["cover"])
            self.assertEqual(
                [p["rel"] for p in scan["pages"]],
                ["Chapter 1/001.webp", "Chapter 1/cover.jpg"],
            )

    def test_excluded_pages_are_dropped(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {"Chapter 1": ["001.webp", "002.webp", "003.webp"]})
            scan = walk_source(root, excluded=["Chapter 1/002.webp"])
            self.assertEqual(
                [p["rel"] for p in scan["pages"]],
                ["Chapter 1/001.webp", "Chapter 1/003.webp"],
            )

    def test_exclusion_matching_ignores_case_and_separator(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {"Chapter 1": ["001.webp", "002.webp"]})
            scan = walk_source(root, excluded=["chapter 1\\002.WEBP"])
            self.assertEqual([p["rel"] for p in scan["pages"]], ["Chapter 1/001.webp"])

    def test_excluded_cover_leaves_no_cover(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {"": ["cover.jpg"], "Chapter 1": ["001.webp"]})
            scan = walk_source(root, excluded=["cover.jpg"])
            self.assertIsNone(scan["cover"])

    def test_chapters_carry_their_folder_name_and_first_page(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {
                "": ["cover.jpg"],
                "Chapter 1": ["001.webp", "002.webp"],
                "Chapter 2": ["001.webp"],
            })
            scan = walk_source(root)
            self.assertEqual(
                [(c["name"], c["first_page"]) for c in scan["chapters"]],
                [("Chapter 1", 0), ("Chapter 2", 2)],
            )

    def test_a_chapter_left_empty_by_exclusions_is_not_a_chapter(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {
                "Chapter 1": ["001.webp"],
                "Chapter 2": ["001.webp"],
            })
            scan = walk_source(root, excluded=["Chapter 1/001.webp"])
            self.assertEqual([c["name"] for c in scan["chapters"]], ["Chapter 2"])
            self.assertEqual([c["first_page"] for c in scan["chapters"]], [0])

    def test_root_pages_are_not_a_named_chapter(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {"": ["001.webp"], "Chapter 1": ["001.webp"]})
            scan = walk_source(root)
            self.assertEqual([c["name"] for c in scan["chapters"]], ["Chapter 1"])


class TocEntryTests(unittest.TestCase):
    def _scan(self, root):
        _make_tree(root, {
            "": ["cover.jpg"],
            "Chapter 1": ["001.webp", "002.webp"],
            "Chapter 2": ["001.webp"],
        })
        return walk_source(root)

    def test_bookmark_anchors_win_over_folder_names(self):
        with tempfile.TemporaryDirectory() as root:
            scan = self._scan(root)
            entries = build_toc_entries(scan, bookmarks=[
                {"relPath": "Chapter 1/001.webp", "name": "The first job"},
                {"relPath": "Chapter 2/001.webp", "name": "Kabane"},
            ])
            self.assertEqual(entries, [(0, "The first job"), (2, "Kabane")])

    def test_an_anchor_on_an_excluded_page_moves_to_the_next_page_in_its_chapter(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {"Chapter 1": ["001.webp", "002.webp", "003.webp"]})
            scan = walk_source(root, excluded=["Chapter 1/001.webp"])
            entries = build_toc_entries(scan, bookmarks=[
                {"relPath": "Chapter 1/001.webp", "name": "Chapter 1"},
            ])
            self.assertEqual(entries, [(0, "Chapter 1")])

    def test_an_anchor_whose_chapter_is_gone_is_skipped(self):
        with tempfile.TemporaryDirectory() as root:
            _make_tree(root, {"Chapter 1": ["001.webp"], "Chapter 2": ["001.webp"]})
            scan = walk_source(root, excluded=["Chapter 1/001.webp"])
            entries = build_toc_entries(scan, bookmarks=[
                {"relPath": "Chapter 1/001.webp", "name": "Gone"},
                {"relPath": "Chapter 2/001.webp", "name": "Kept"},
            ])
            self.assertEqual(entries, [(0, "Kept")])

    def test_several_anchors_inside_one_chapter_are_all_kept(self):
        with tempfile.TemporaryDirectory() as root:
            scan = self._scan(root)
            entries = build_toc_entries(scan, bookmarks=[
                {"relPath": "Chapter 1/001.webp", "name": "Part one"},
                {"relPath": "Chapter 1/002.webp", "name": "Part two"},
            ])
            self.assertEqual(entries, [(0, "Part one"), (1, "Part two")])

    def test_anchors_are_returned_in_page_order(self):
        with tempfile.TemporaryDirectory() as root:
            scan = self._scan(root)
            entries = build_toc_entries(scan, bookmarks=[
                {"relPath": "Chapter 2/001.webp", "name": "Second"},
                {"relPath": "Chapter 1/001.webp", "name": "First"},
            ])
            self.assertEqual(entries, [(0, "First"), (2, "Second")])

    def test_comicinfo_bookmarks_are_used_when_no_anchors_exist(self):
        with tempfile.TemporaryDirectory() as root:
            scan = self._scan(root)
            entries = build_toc_entries(scan, comicinfo_bookmarks=[(2, "Kabane")])
            self.assertEqual(entries, [(2, "Kabane")])

    def test_folder_names_are_the_last_resort(self):
        with tempfile.TemporaryDirectory() as root:
            scan = self._scan(root)
            self.assertEqual(
                build_toc_entries(scan),
                [(0, "Chapter 1"), (2, "Chapter 2")],
            )

    def test_page_indices_account_for_the_cover_and_for_spreads(self):
        # Source page 1 was split into two pages of the book, so every later
        # page shifts by one.  The cover occupies page 0.
        page_to_book_page = {0: 1, 1: 2, 2: 4, 3: 5}
        self.assertEqual(
            rekey_toc_entries([(0, "One"), (3, "Two")], page_to_book_page),
            [(1, "One"), (5, "Two")],
        )


class ComicInfoTests(unittest.TestCase):
    XML = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ComicInfo>\n'
        '  <Series>Kemono Jihen</Series>\n'
        '  <Volume>1</Volume>\n'
        '  <Writer>Aimoto Sho</Writer>\n'
        '  <Translator>Translator: someone</Translator>\n'
        '  <LanguageISO>ru</LanguageISO>\n'
        '  <Manga>YesAndRightToLeft</Manga>\n'
        '</ComicInfo>\n'
    )

    def _write(self, root, xml=None):
        with open(os.path.join(root, "ComicInfo.xml"), "w", encoding="utf-8") as f:
            f.write(self.XML if xml is None else xml)

    def test_title_is_series_plus_volume(self):
        with tempfile.TemporaryDirectory() as root:
            self._write(root)
            meta = read_comicinfo(root)
            self.assertEqual(meta["title"], "Kemono Jihen, Vol. 1")
            self.assertEqual(meta["series"], "Kemono Jihen")
            self.assertEqual(meta["volume"], "1")

    def test_translators_come_after_real_authors(self):
        with tempfile.TemporaryDirectory() as root:
            self._write(root)
            self.assertEqual(
                read_comicinfo(root)["authors"],
                ["Aimoto Sho", "Translator: someone"],
            )

    def test_language_and_reading_direction_are_read(self):
        with tempfile.TemporaryDirectory() as root:
            self._write(root)
            meta = read_comicinfo(root)
            self.assertEqual(meta["language"], "ru")
            self.assertEqual(meta["reading_direction"], "rtl")

    def test_translator_teams_stay_together_through_conversion_metadata(self):
        from maic._comicinfo import read_title_author, split_people
        from maic._epub_native import author_line

        with tempfile.TemporaryDirectory() as root:
            for credit in (
                "Перевод: Team A, Team B,Team C",
                "Перевод: Team A,  Team B, , Team C,",
                "Перевод: Team A‚ Team B‚ Team C",
            ):
                with self.subTest(credit=credit):
                    xml = self.XML.replace("Translator: someone", credit)
                    self._write(root, xml)
                    expected = ["Aimoto Sho", "Перевод: Team A‚ Team B‚ Team C"]
                    self.assertEqual(read_comicinfo(root)["authors"], expected)
                    # The conversion route also passes authors as a comma-joined
                    # string; this round trip must preserve the team grouping.
                    _, authors = read_title_author(root)
                    self.assertEqual(split_people(authors), expected)
                    self.assertEqual(
                        author_line(split_people(authors)),
                        "Aimoto Sho‚ Перевод: Team A‚ Team B‚ Team C",
                    )
                    with open(os.path.join(root, "ComicInfo.xml"), encoding="utf-8") as f:
                        self.assertEqual(f.read(), xml)

    def test_a_missing_file_yields_empty_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            meta = read_comicinfo(root)
            self.assertEqual(meta["title"], "")
            self.assertEqual(meta["authors"], [])
            self.assertIsNone(meta["reading_direction"])
            self.assertEqual(meta["publisher"], "")
            self.assertEqual(meta["issue_date"], "")

    def test_the_publisher_and_the_release_date_are_read(self):
        xml = (
            '<ComicInfo>\n'
            '  <Series>S</Series>\n'
            '  <Publisher>Kodansha</Publisher>\n'
            '  <Year>2023</Year>\n'
            '  <Month>3</Month>\n'
            '  <Day>1</Day>\n'
            '</ComicInfo>\n'
        )
        with tempfile.TemporaryDirectory() as root:
            self._write(root, xml)
            meta = read_comicinfo(root)
            self.assertEqual(meta["publisher"], "Kodansha")
            self.assertEqual(meta["issue_date"], "2023-03-01")

    def test_a_year_on_its_own_is_still_a_date(self):
        # ComicInfo makes Month and Day optional, but every store KFX carries a
        # full ISO issue_date ("2023-03-01"), so the missing halves become the
        # first of January rather than a shorter string nothing else writes.
        xml = '<ComicInfo><Series>S</Series><Year>2023</Year></ComicInfo>'
        with tempfile.TemporaryDirectory() as root:
            self._write(root, xml)
            self.assertEqual(read_comicinfo(root)["issue_date"], "2023-01-01")

    def test_a_date_with_no_year_is_no_date(self):
        # Month and Day alone name no point in time; a placeholder year would
        # be an invention, and this metadata is meant to be read as fact.
        xml = '<ComicInfo><Series>S</Series><Month>3</Month><Day>1</Day></ComicInfo>'
        with tempfile.TemporaryDirectory() as root:
            self._write(root, xml)
            self.assertEqual(read_comicinfo(root)["issue_date"], "")

    def test_a_date_that_is_not_a_date_is_dropped(self):
        xml = '<ComicInfo><Series>S</Series><Year>soon</Year><Month>13</Month></ComicInfo>'
        with tempfile.TemporaryDirectory() as root:
            self._write(root, xml)
            self.assertEqual(read_comicinfo(root)["issue_date"], "")

    def test_the_sample_file_names_neither(self):
        with tempfile.TemporaryDirectory() as root:
            self._write(root)
            meta = read_comicinfo(root)
            self.assertEqual(meta["publisher"], "")
            self.assertEqual(meta["issue_date"], "")

    def test_page_bookmarks_are_read_as_toc_anchors(self):
        xml = (
            '<ComicInfo>\n'
            '  <Series>S</Series>\n'
            '  <Pages>\n'
            '    <Page Image="0" Bookmark="One"/>\n'
            '    <Page Image="4" Bookmark="Two"/>\n'
            '    <Page Image="7"/>\n'
            '  </Pages>\n'
            '</ComicInfo>\n'
        )
        with tempfile.TemporaryDirectory() as root:
            self._write(root, xml)
            self.assertEqual(read_comicinfo(root)["bookmarks"], [(0, "One"), (4, "Two")])

    def test_the_existing_title_and_author_pair_is_unchanged(self):
        # routes_convert's _read_comicinfo_title_author is the shipping path's
        # entry point and must keep returning exactly what it did before.
        from maic.routes_convert import _read_comicinfo_title_author

        with tempfile.TemporaryDirectory() as root:
            self._write(root)
            self.assertEqual(
                _read_comicinfo_title_author(root),
                ("Kemono Jihen, Vol. 1", "Aimoto Sho, Translator: someone"),
            )

    def test_vol_prefix_is_honoured(self):
        with tempfile.TemporaryDirectory() as root:
            self._write(root)
            self.assertEqual(
                read_comicinfo(root, vol_prefix="Том")["title"],
                "Kemono Jihen, Том 1",
            )


class PageGroupsFromDirTests(unittest.TestCase):
    """The driver that hands the walk's result to build_native_kfx_book."""

    def _image(self, path, size=(60, 90), fmt=None, color=(200, 30, 30)):
        from PIL import Image

        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new("RGB", size, color).save(path, format=fmt)

    def _open(self, page):
        import io as _io

        from PIL import Image

        return Image.open(_io.BytesIO(page["data"])).convert("RGB")

    def assertPixelChannels(self, page, xy):
        return self._open(page).getpixel(xy)

    def assertPixel(self, page, xy, expected, tolerance=12):
        """Pages come back as JPEG, so colours are compared with a tolerance."""
        actual = self._open(page).getpixel(xy)
        for got, want in zip(actual, expected):
            if abs(got - want) > tolerance:
                self.fail("pixel %s is %s, expected about %s" % (xy, actual, expected))

    def _tree(self, root):
        self._image(os.path.join(root, "cover.jpg"), (40, 60))
        self._image(os.path.join(root, "Chapter 1", "001.webp"), (60, 90))
        self._image(os.path.join(root, "Chapter 1", "002.webp"), (60, 90))
        self._image(os.path.join(root, "Chapter 2", "001.webp"), (60, 90))

    def test_previews_are_built_by_default(self):
        # A preview only exists at all once a page is padded to a canvas, so
        # this needs canvas+resize the way test_the_preview_is_built_from_...
        # does below.  The cover is exempt from resizing on purpose (it is
        # never cropped, enlarged or padded), so it never carries one either
        # way; the check is scoped to the pages that can.
        from maic._page_groups import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(
                root, canvas=(1272, 1696), resize=True, resize_cover=True)
            self.assertTrue(all(p.get("thumb_data") for g in groups[1:] for p in g))

    def test_a_serializer_without_previews_does_not_pay_for_them(self):
        # MOBI writes no page previews.  Building them would be a 512px
        # resize and a re-encode per page, thrown away.
        from maic._page_groups import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(
                root, canvas=(1272, 1696), resize=True, build_previews=False)
            self.assertFalse(any(p.get("thumb_data") for g in groups for p in g))

    def test_a_panorama_is_rotated_by_default(self):
        from maic._page_groups import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "cover.jpg"), (40, 60))
            self._image(os.path.join(root, "001.webp"), (2000, 1000))
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696))
            self.assertEqual([len(g) for g in groups], [1, 1])

    def test_no_rotate_bisects_the_panorama_instead(self):
        # 2000x1000 is past the bisect threshold, so it is normally turned
        # sideways as one page; with rotate_spreads off it comes out as the
        # two halves of a facing pair.
        from maic._page_groups import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "cover.jpg"), (40, 60))
            self._image(os.path.join(root, "001.webp"), (2000, 1000))
            groups, _ = page_groups_from_dir(
                root, canvas=(1272, 1696), rotate_spreads=False)
            self.assertEqual([len(g) for g in groups], [1, 2])

    def test_cover_is_group_zero_and_pages_follow_one_per_group(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root)
            self.assertEqual([len(g) for g in groups], [1, 1, 1, 1])
            self.assertEqual(groups[0][0]["rel"], "cover.jpg")
            self.assertEqual(
                [g[0]["rel"] for g in groups[1:]],
                ["Chapter 1/001.webp", "Chapter 1/002.webp", "Chapter 2/001.webp"],
            )

    def test_saved_watermark_list_limits_only_watermark_processing(self):
        from maic._page_groups import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "001.webp"))
            self._image(os.path.join(root, "002.webp"))
            captured = {}

            def fake_page(path, rel, **options):
                captured[rel] = options
                return [{
                    "data": b"page",
                    "width": 60,
                    "height": 90,
                    "rel": rel,
                    "path": path,
                }]

            with patch("maic._page_groups._pages_from_file", side_effect=fake_page), patch(
                "maic.autonomous._load_artifact_profiles",
                return_value=[{"id": "bilibili"}],
            ):
                page_groups_from_dir(
                    root,
                    crop=True,
                    watermarks=True,
                    watermark_matches=["001.webp"],
                    build_previews=False,
                )

            self.assertTrue(captured["001.webp"]["artifact_cleanup"])
            self.assertTrue(captured["001.webp"]["artifact_profiles"])
            self.assertIsNone(captured["002.webp"]["artifact_cleanup"])
            self.assertIsNone(captured["002.webp"]["artifact_profiles"])
            self.assertTrue(captured["002.webp"]["crop"])

    def test_images_inside_zip_chapters_reach_the_page_pipeline(self):
        import io

        from PIL import Image

        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "cover.jpg"), (40, 60))
            with zipfile.ZipFile(os.path.join(root, "Chapter 1.zip"), "w") as archive:
                for name, color in (("002.png", (20, 180, 20)), ("001.png", (180, 20, 20))):
                    encoded = io.BytesIO()
                    Image.new("RGB", (60, 90), color).save(encoded, "PNG")
                    archive.writestr(name, encoded.getvalue())

            groups, toc = page_groups_from_dir(root)
            self.assertEqual([group[0]["rel"] for group in groups], [
                "cover.jpg", "Chapter 1/001.png", "Chapter 1/002.png",
            ])
            self.assertEqual(toc, [(1, "Chapter 1")])
            self.assertTrue(all(group[0]["data"][:2] == b"\xff\xd8" for group in groups[1:]))

    def test_formats_kfx_cannot_carry_are_re_encoded_as_jpeg(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root)
            page = groups[1][0]
            self.assertEqual(page["data"][:2], b"\xff\xd8")
            self.assertEqual((page["width"], page["height"]), (60, 90))

    def test_a_jpeg_page_is_passed_through_untouched(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            with open(os.path.join(root, "cover.jpg"), "rb") as f:
                original = f.read()
            groups, _ = page_groups_from_dir(root)
            self.assertEqual(groups[0][0]["data"], original)

    def test_toc_entries_come_back_as_page_indices(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            _, toc = page_groups_from_dir(root, bookmarks=[
                {"relPath": "Chapter 2/001.webp", "name": "Two"},
                {"relPath": "Chapter 1/001.webp", "name": "One"},
            ])
            # the cover is page 0, so the first page of chapter one is page 1
            self.assertEqual(toc, [(1, "One"), (3, "Two")])

    def test_chapter_folders_are_the_default_toc(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            _, toc = page_groups_from_dir(root)
            self.assertEqual(toc, [(1, "Chapter 1"), (3, "Chapter 2")])

    def test_excluded_pages_never_reach_the_generator(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, excluded=["Chapter 1/002.webp"])
            self.assertEqual(
                [g[0]["rel"] for g in groups],
                ["cover.jpg", "Chapter 1/001.webp", "Chapter 2/001.webp"],
            )

    def test_the_asset_id_follows_the_book_s_content(self):
        from maic._kfx_native import content_asset_id

        first = [[{"width": 60, "height": 90, "data": b"a" * 100}]]
        same = [[{"width": 60, "height": 90, "data": b"b" * 100}]]
        other = [[{"width": 60, "height": 90, "data": b"a" * 101}]]
        self.assertEqual(content_asset_id("T", first), content_asset_id("T", same))
        self.assertNotEqual(content_asset_id("T", first), content_asset_id("T", other))
        self.assertNotEqual(content_asset_id("T", first), content_asset_id("U", first))

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_building_the_same_book_twice_gives_the_same_bytes(self):
        # A Kindle keeps its reading state and Page Flip index in <name>.sdr,
        # keyed by file name.  A rebuild that looks new inside but carries the
        # old name leaves the device showing stale previews until it re-indexes.
        from maic._kfx_native import build_kfx_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            first = os.path.join(root, "first.kfx")
            second = os.path.join(root, "second.kfx")
            for out in (first, second):
                build_kfx_from_dir(root, out, title="T", excluded=[], bookmarks=[],
                                   nocrop=[], custom_crops={}, custom_splits={},
                                   edit_ops={}, extra_margin={})
            with open(first, "rb") as a, open(second, "rb") as b:
                self.assertEqual(a.read(), b.read())

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_log_says_what_the_book_calls_itself(self):
        # An EBOK build is indistinguishable from a PDOC one until the device
        # shows a blank tile, so the log has to name it while it is being made.
        from maic._kfx_native import build_kfx_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            lines = []
            build_kfx_from_dir(root, os.path.join(root, "b.kfx"), title="T", excluded=[],
                               bookmarks=[], nocrop=[], custom_crops={}, custom_splits={},
                               edit_ops={}, extra_margin={}, log_fn=lines.append)
            self.assertTrue(any("PDOC" in line for line in lines), lines[-5:])
            self.assertFalse(any("WARN" in line and "EBOK" in line for line in lines))

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_an_ebok_build_says_the_library_tile_will_be_blank(self):
        from maic._kfx_native import build_kfx_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            lines = []
            build_kfx_from_dir(root, os.path.join(root, "b.kfx"), title="T", cde_type="EBOK",
                               excluded=[], bookmarks=[], nocrop=[], custom_crops={},
                               custom_splits={}, edit_ops={}, extra_margin={}, log_fn=lines.append)
            warning = [line for line in lines if "WARN" in line and "EBOK" in line]
            self.assertTrue(warning, lines[-5:])
            self.assertIn("cover", warning[0].lower())

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_every_author_reaches_the_book_not_just_the_first(self):
        # The KCC path merges names into one <dc:creator>; the generator used to
        # keep authors[0] and drop the translator credit with it.
        from maic._comicinfo import AUTHOR_SEPARATOR
        from maic._kfx_native import build_native_kfx_book, page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            with open(os.path.join(root, "ComicInfo.xml"), "w", encoding="utf-8") as f:
                f.write(ComicInfoTests.XML.replace(
                    "Translator: someone", "Перевод: Team A, Team B"))
            groups, _ = page_groups_from_dir(root)
            book = build_native_kfx_book(
                groups, title="T", authors=read_comicinfo(root)["authors"],
                thumbnails=False,
            )
            meta = book.get_yj_metadata_from_book()
            self.assertEqual(
                meta.authors,
                [AUTHOR_SEPARATOR.join(["Aimoto Sho", "Перевод: Team A", "Team B"])],
            )

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_publisher_and_the_date_reach_the_book(self):
        # Every one of the 14 store KFX files carries both in
        # kindle_title_metadata; a MAiC book used to carry neither.
        from maic._kfx_native import build_native_kfx_book, page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root)
            book = build_native_kfx_book(
                groups, title="T", thumbnails=False,
                publisher="Kodansha", issue_date="2023-03-01",
            )
            meta = book.get_yj_metadata_from_book()
        self.assertEqual(meta.publisher, "Kodansha")
        self.assertEqual(meta.issue_date, "2023-03-01")

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_a_source_that_names_neither_gets_the_program_and_the_day(self):
        # Amazon's Send-to-Kindle conversion writes publisher="" and dates the
        # book the day it ran.  A blank publisher tells a reader nothing, so a
        # book nobody published is published by whatever built it.
        from datetime import date

        from maic._kfx_native import build_native_kfx_book, page_groups_from_dir
        from maic.version import BUILD_STAMP, __version__

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root)
            book = build_native_kfx_book(groups, title="T", thumbnails=False)
            meta = book.get_yj_metadata_from_book()
        self.assertEqual(meta.publisher, BUILD_STAMP)
        self.assertIn(__version__, meta.publisher)
        self.assertEqual(meta.issue_date, date.today().isoformat())

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_source_still_wins_over_the_stamp(self):
        # The fallback must not overwrite a real publisher or release date.
        from maic._kfx_native import build_native_kfx_book, page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root)
            book = build_native_kfx_book(
                groups, title="T", thumbnails=False, publisher="Kodansha")
            meta = book.get_yj_metadata_from_book()
        self.assertEqual(meta.publisher, "Kodansha")
        self.assertNotIn("MAiC", meta.publisher)

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_comicinfo_carries_the_publisher_and_date_into_a_folder_build(self):
        from kfxlib import YJ_Book

        from maic._kfx_native import build_kfx_from_dir

        xml = (
            '<ComicInfo><Series>S</Series><Publisher>Kodansha</Publisher>'
            '<Year>2023</Year><Month>3</Month><Day>1</Day></ComicInfo>'
        )
        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            with open(os.path.join(root, "ComicInfo.xml"), "w", encoding="utf-8") as f:
                f.write(xml)
            out = os.path.join(root, "out.kfx")
            build_kfx_from_dir(root, out, excluded=[], bookmarks=[], nocrop=[],
                               custom_crops={}, custom_splits={}, edit_ops={},
                               extra_margin={})
            book = YJ_Book(out)
            book.decode_book()
            meta = book.get_yj_metadata_from_book()
        self.assertEqual(meta.publisher, "Kodansha")
        self.assertEqual(meta.issue_date, "2023-03-01")
        self.assertEqual(meta.cde_content_type, "PDOC")
        self.assertEqual(len(meta.asin), 32)
        self.assertIsNotNone(meta.cover_image_data)

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_publisher_and_date_survive_the_trip_through_an_epub(self):
        # The two routes to a KFX have to agree.  folder -> KFX reads ComicInfo
        # directly; folder -> EPUB -> KFX can only carry what the EPUB wrote,
        # so a book converted the long way used to arrive with the build stamp
        # where its real publisher should be.
        from kfxlib import YJ_Book

        from maic._epub_native import build_epub_from_dir
        from maic._kfx_native import build_kfx_from_epub

        xml = (
            '<ComicInfo><Series>S</Series><Publisher>Kodansha</Publisher>'
            '<Year>2023</Year><Month>3</Month><Day>1</Day></ComicInfo>'
        )
        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            with open(os.path.join(root, "ComicInfo.xml"), "w", encoding="utf-8") as f:
                f.write(xml)
            epub = os.path.join(root, "out.epub")
            out = os.path.join(root, "out.kfx")
            build_epub_from_dir(root, epub)
            build_kfx_from_epub(epub, out)
            book = YJ_Book(out)
            book.decode_book()
            meta = book.get_yj_metadata_from_book()
        self.assertEqual(meta.publisher, "Kodansha")
        self.assertEqual(meta.issue_date, "2023-03-01")

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_native_kfx_document_flags_follow_the_rtl_checkbox(self):
        from maic._kfx_native import build_native_kfx_book, page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root)
            for direction, expected_symbol in (("rtl", "$375"), ("ltr", "$376")):
                with self.subTest(direction=direction):
                    book = build_native_kfx_book(
                        groups,
                        title="T",
                        thumbnails=False,
                        reading_direction=direction,
                    )
                    flags = book.fragments.get("$538")
                    self.assertIsNotNone(flags)
                    self.assertEqual(str(flags.value["$192"]), expected_symbol)
                    # Comics use horizontal writing in either reading order;
                    # page progression is carried by $192 alone.
                    self.assertEqual(str(flags.value["$560"]), "$557")

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_a_page_node_keeps_its_own_direction_whichever_way_the_book_pages(self):
        # $192 means two different things in the two places it appears.  In
        # $538 it is the book's page progression and follows the checkbox; on a
        # page node it is the direction of that box's own content, and all 14
        # reference store files write $376 there in a right-to-left book --
        # as does Amazon's own conversion of a MAiC EPUB that asked for RTL.
        # Applying the book's direction to the nodes too is the one thing MAiC
        # did that no reference file does.
        from maic._kfx_native import build_native_kfx_book, page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root)
            for direction in ("rtl", "ltr"):
                with self.subTest(direction=direction):
                    book = build_native_kfx_book(
                        groups, title="T", thumbnails=False,
                        reading_direction=direction,
                    )
                    found = []
                    for fragment in book.fragments:
                        if str(fragment.ftype) in ("$259", "$260"):
                            self._collect_direction(fragment.value, found)
                    self.assertTrue(found, "no page node carried $192")
                    self.assertEqual(set(found), {"$376"})

    def _collect_direction(self, value, found):
        value = getattr(value, "value", value)
        if isinstance(value, list):
            for item in value:
                self._collect_direction(item, found)
        elif hasattr(value, "items"):
            for key, item in value.items():
                if str(key) == "$192":
                    found.append(str(item))
                self._collect_direction(item, found)

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_location_map_counts_pages_inside_facing_sections(self):
        # kfxlib's approximate map resets per section, so two pages paired into
        # one facing section used to count as one location.  The map must point
        # at each image node instead: one image = one page = one location.
        from maic._kfx_native import (
            build_native_kfx_book,
            finalize_native_kfx_book,
            page_groups_from_dir,
            page_locations_from_position_info,
        )

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, facing_pages=True)
            self.assertEqual([len(group) for group in groups], [1, 2, 1])

            book = build_native_kfx_book(groups, title="T", thumbnails=False)
            pos_info = book.collect_content_position_info()
            self.assertEqual(len(book.generate_approximate_locations(pos_info)), 3)
            expected = page_locations_from_position_info(pos_info)
            self.assertEqual(len(expected), 4)

            finalize_native_kfx_book(book)
            location_map = book.fragments.get("$550", first=True)
            actual = location_map.value[0]["$182"]
            self.assertEqual(len(actual), 4)
            self.assertEqual(
                [(entry["$155"], entry["$143"]) for entry in actual],
                [(chunk.eid, chunk.eid_offset) for chunk in expected],
            )

    def test_a_wide_page_becomes_one_section_holding_two_halves(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "003.webp"), (1918, 1400))
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696))
            self.assertEqual([len(g) for g in groups], [1, 1, 1, 2, 1])
            self.assertEqual(
                [(p["width"], p["height"]) for p in groups[3]],
                [(959, 1400), (959, 1400)],
            )

    def test_force_spread_preview_matches_only_the_encoded_inner_edges(self):
        import io

        from PIL import Image

        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "spread.png")
            source = Image.new("RGB", (160, 100), (255, 255, 255))
            source.paste((40, 40, 40), (79, 0, 80, 100))
            source.paste((245, 245, 245), (80, 0, 81, 100))
            source.save(path)

            plain, _ = page_groups_from_dir(
                root, canvas=(100, 150), page_format="png"
            )
            lines = []
            forced, _ = page_groups_from_dir(
                root,
                canvas=(100, 150),
                page_format="png",
                force_spread_preview=True,
                log_fn=lines.append,
            )
            auto_lines = []
            automatic, _ = page_groups_from_dir(
                root,
                canvas=(100, 150),
                page_format="png",
                spread_preview_mode="auto",
                log_fn=auto_lines.append,
            )

            def inner_edges(group):
                right = Image.open(io.BytesIO(group[0]["data"])).convert("RGB")
                left = Image.open(io.BytesIO(group[1]["data"])).convert("RGB")
                return right.getpixel((0, 50))[0], left.getpixel((left.width - 1, 50))[0]

            self.assertEqual(inner_edges(plain[0]), (245, 40))
            self.assertEqual(inner_edges(forced[0]), (40, 40))
            self.assertEqual(inner_edges(automatic[0]), (40, 40))
            self.assertTrue(any("SPREAD PREVIEW" in line for line in lines), lines)
            self.assertTrue(any("auto correction" in line for line in auto_lines), auto_lines)
            with Image.open(path) as untouched:
                self.assertEqual(untouched.convert("RGB").getpixel((80, 50))[0], 245)

    def test_uniform_black_spread_gets_a_signal_after_resize_and_encoding(self):
        from PIL import Image
        from maic._page_groups import _pages_from_file

        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "spread.png")
            # Exact failure on Berserk 19 170-171: all inner pixels are 1;
            # darker-pixel matching alone cannot change anything.
            Image.new("RGB", (160, 100), (1, 1, 1)).save(path)
            with open(path, "rb") as source:
                source_bytes = source.read()
            for fmt in ("png", "jpg"):
                for mode in (0, 1, 2):
                    with self.subTest(fmt=fmt, mode=mode):
                        lines = []
                        pages = _pages_from_file(
                            path, "spread.png", canvas=(100, 150), resize=True,
                            quality=80, page_format=fmt, spread_preview_mode=mode,
                            log_fn=lines.append,
                        )
                        right, left = [self._open(page) for page in pages]
                        self.assertEqual([p.size for p in (right, left)],
                                         [(120, 150), (120, 150)])
                        for image, edge_x in ((right, 0), (left, 119)):
                            values = [image.getpixel((edge_x, y))[0] for y in range(128)]
                            if mode:
                                self.assertGreater(max(values) - min(values), 2)
                            else:
                                self.assertLessEqual(max(values) - min(values), 1)
                        if fmt == "png":
                            self.assertEqual(right.getpixel((1, 4)), (1, 1, 1))
                            self.assertEqual(left.getpixel((118, 4)), (1, 1, 1))
                            if mode:
                                self.assertEqual(right.getpixel((0, 4)), (32, 32, 32))
                                self.assertEqual(left.getpixel((119, 4)), (32, 32, 32))
                                self.assertEqual(right.getpixel((0, 5)), (1, 1, 1))
                        self.assertEqual(any("black-fold signal" in s for s in lines), bool(mode))
            with open(path, "rb") as source:
                self.assertEqual(source.read(), source_bytes)

    def test_nocrop_spread_keeps_complete_halves_with_black_fold_signal(self):
        from PIL import Image
        from maic._page_groups import _pages_from_file, page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "cover.jpg"), (40, 60))
            chapter = os.path.join(root, "Chapter 1")
            os.makedirs(chapter)
            path = os.path.join(chapter, "spread.png")
            source = Image.new("L", (140, 100), 1)
            source.paste(220, (0, 0, 8, 2))
            source.paste(220, (132, 98, 140, 100))
            source.save(path)
            with open(path, "rb") as f:
                original_bytes = f.read()
            captured = {}

            def record(path, rel, **options):
                captured[rel] = options["crop"]
                return _pages_from_file(path, rel, **options)

            options = dict(canvas=(1400, 1920), resize=True, grayscale=True,
                           page_format="png", quality=80, spread_preview_mode=1)
            with patch("maic._page_groups._pages_from_file", side_effect=record):
                groups, _ = page_groups_from_dir(
                    root, crop=True, nocrop=["Chapter 1/spread.png"],
                    facing_pages=False, **options)
            self.assertFalse(captured["Chapter 1/spread.png"])
            control = _pages_from_file(path, "Chapter 1/spread.png", crop=False, **options)
            self.assertEqual([p["data"] for p in groups[-1]], [p["data"] for p in control])
            self.assertEqual([(p["width"], p["height"]) for p in groups[-1]],
                             [(1344, 1920), (1344, 1920)])
            with open(path, "rb") as f:
                self.assertEqual(f.read(), original_bytes)

    def test_auto_spread_preview_uses_two_pixels_only_for_deep_black_joins(self):
        from PIL import Image

        from maic._page_groups import _pages_from_file

        # Edge columns select the black-coverage threshold. The next pair
        # deliberately differs, so the decoded PNG reveals the actual band.
        # The third pair must remain untouched in every mode.
        cases = (
            (80, 1, 2),  # at the threshold: Auto corrects two pixels
            (50, 1, 1),  # an ordinary discontinuous join: one pixel
            (79, 1, 0),  # below the threshold: already likely, unchanged
            (80, 0, 0),  # Off
            (80, 2, 1),  # Always retains its existing one-pixel correction
        )
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "spread.png")
            for black_rows, mode, expected_band in cases:
                with self.subTest(black_rows=black_rows, mode=mode):
                    source = Image.new("L", (160, 100), 255)
                    for y in range(100):
                        before, after = (0, 8) if y < black_rows else (40, 245)
                        for x, value in ((79, before), (80, after),
                                         (78, 20), (81, 220), (77, 50), (82, 250)):
                            source.putpixel((x, y), value)
                    source.save(path)
                    lines = []
                    pages = _pages_from_file(
                        path, "spread.png", canvas=(100, 150),
                        page_format="png", spread_preview_mode=mode,
                        log_fn=lines.append,
                    )
                    right, left = [self._open(page) for page in pages]
                    self.assertEqual(right.size, (80, 100))
                    self.assertEqual(left.size, (80, 100))
                    self.assertEqual(right.getpixel((0, 25))[0], 0 if expected_band else 8)
                    self.assertEqual(left.getpixel((79, 25))[0], 0)
                    self.assertEqual(right.getpixel((1, 25))[0], 20 if expected_band == 2 else 220)
                    self.assertEqual(left.getpixel((78, 25))[0], 20)
                    self.assertEqual(right.getpixel((2, 25))[0], 250)
                    self.assertEqual(left.getpixel((77, 25))[0], 50)
                    if expected_band:
                        self.assertTrue(any(f"matched {expected_band} px" in line for line in lines), lines)
                    else:
                        self.assertFalse(any("matched" in line for line in lines), lines)

    def test_auto_spread_preview_matches_one_pixel_on_rent_07_like_fold(self):
        from PIL import Image
        from maic._page_groups import _pages_from_file

        # 84% joint ink, 82% solid ink, 16% agreement, no shared deep black.
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "spread.png")
            source = Image.new("L", (160, 100), 255)
            for y in range(84):
                source.putpixel((79, y), 30)
                source.putpixel((80, y), 172 if y < 82 else 244)
            source.paste(61, (78, 0, 79, 100))
            source.paste(188, (81, 0, 82, 100))
            source.save(path)
            def run(mode):
                lines = []
                pages = _pages_from_file(
                    path, "spread.png", canvas=(100, 150), page_format="png",
                    righttoleft=True, spread_preview_mode=mode, log_fn=lines.append,
                )
                self.assertEqual(len(pages), 2)
                return [self._open(page) for page in pages], lines
            (off_right, off_left), _ = run("off")
            (auto_right, auto_left), lines = run("auto")
            self.assertTrue(any("matched 1 px" in line for line in lines), lines)
            self.assertEqual(auto_left.tobytes(), off_left.tobytes())
            self.assertEqual(auto_right.crop((1, 0, 80, 100)).tobytes(),
                             off_right.crop((1, 0, 80, 100)).tobytes())
            self.assertEqual(auto_right.getpixel((0, 25))[0], 30)
            self.assertEqual(off_right.getpixel((0, 25))[0], 172)

    def test_auto_spread_preview_leaves_a_likely_join_unchanged(self):
        from PIL import Image

        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "spread.png")
            Image.new("RGB", (160, 100), (80, 80, 80)).save(path)
            lines = []
            page_groups_from_dir(
                root,
                canvas=(100, 150),
                page_format="png",
                spread_preview_mode=1,
                log_fn=lines.append,
            )
            self.assertTrue(any("already likely" in line for line in lines), lines)

    def test_without_a_canvas_nothing_is_split(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "003.webp"), (1918, 1400))
            groups, _ = page_groups_from_dir(root)
            self.assertEqual([len(g) for g in groups], [1, 1, 1, 1, 1])

    def test_a_split_spread_moves_the_chapters_after_it_by_a_page(self):
        # A cut spread is one section still, but two pages of the book, and a
        # TOC entry counts pages -- the same numbering the page list shows the
        # reader.  So chapter two moves on by one and chapter one, which is
        # before the cut, does not move at all.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "003.webp"), (1918, 1400))
            _, plain = page_groups_from_dir(root)
            _, split = page_groups_from_dir(root, canvas=(1272, 1696))
            self.assertEqual(plain, [(1, "Chapter 1"), (4, "Chapter 2")])
            self.assertEqual(split, [(1, "Chapter 1"), (5, "Chapter 2")])

    def test_every_page_ends_up_at_the_render_height(self):
        # The invariant the resize exists for: whatever a page started as, it
        # is drawn at one height.  That height is above the screen -- the
        # device performs the last reduction, which is what keeps paper flat.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "003.webp"), (1918, 1400))
            self._image(os.path.join(root, "Chapter 1", "004.webp"), (2400, 3600))
            groups, _ = page_groups_from_dir(
                root, canvas=(1272, 1696), resize=True, resize_cover=True)
            heights = {p["height"] for g in groups[1:] for p in g}
            self.assertEqual(heights, {1920})

    def test_the_cover_is_brought_to_the_render_height_too(self):
        # A source-sized cover must not become the viewport for the pages that
        # follow it.  It keeps its aspect and receives no baked padding, so a
        # two-by-three source stays 1280 wide where a page would be padded out.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(
                root, canvas=(1272, 1696), resize=True, resize_cover=True)
            self.assertEqual((groups[0][0]["width"], groups[0][0]["height"]), (1280, 1920))
            self.assertEqual(groups[1][0]["height"], 1920)

    def test_without_resize_the_cover_keeps_its_own_size(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696))
            self.assertEqual((groups[0][0]["width"], groups[0][0]["height"]), (40, 60))

    def test_resize_fills_the_canvas_and_leaves_halves_contained(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "003.webp"), (1918, 1400))
            groups, _ = page_groups_from_dir(
                root, canvas=(1272, 1696), resize=True, resize_cover=True)
            self.assertEqual((groups[1][0]["width"], groups[1][0]["height"]), (1400, 1920))
            # A half keeps its own width at the render height: padding it would
            # put a bar between the two halves where they meet.
            self.assertEqual(
                [(p["width"], p["height"]) for p in groups[3]],
                [(1315, 1920), (1315, 1920)],
            )
            # The cover reaches the render height too, without being padded.
            self.assertEqual((groups[0][0]["width"], groups[0][0]["height"]), (1280, 1920))

    def test_a_sidecar_split_cuts_where_it_says(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "003.webp"), (1918, 1400))
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696), custom_splits={
                "Chapter 1/003.webp": {"axis": "x", "split": 700,
                                       "width": 1918, "height": 1400},
            })
            # Right half first for manga: the cut at 700 leaves 1218 then 700.
            self.assertEqual(
                [(p["width"], p["height"]) for p in groups[3]],
                [(1218, 1400), (700, 1400)],
            )

    def test_a_sidecar_split_beats_the_automatic_one(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "003.webp"), (1918, 1400))
            plain, _ = page_groups_from_dir(root, canvas=(1272, 1696))
            self.assertEqual([(p["width"], p["height"]) for p in plain[3]],
                             [(959, 1400), (959, 1400)])

    def test_a_sidecar_crop_box_is_applied_to_its_page(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, custom_crops={
                "Chapter 1/001.webp": {
                    "left": 10, "top": 20, "right": 49, "bottom": 69,
                    "width": 60, "height": 90,
                },
            })
            self.assertEqual((groups[1][0]["width"], groups[1][0]["height"]), (40, 50))
            self.assertEqual((groups[2][0]["width"], groups[2][0]["height"]), (60, 90))

    def test_native_resize_receives_aspect_crop_for_vertical_gradient_sides(self):
        from PIL import Image

        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            path = os.path.join(root, "Chapter 1", "001.webp")
            image = Image.new("RGB", (160, 192))
            for y in range(image.height):
                gradient = int(round(255 * y / (image.height - 1)))
                for x in range(image.width):
                    value = gradient if x < 12 or x >= 148 else (
                        35 if ((x // 7 + y // 9) % 2) else 220
                    )
                    image.putpixel((x, y), (value, value, value))
            image.save(path, format="WEBP", lossless=True)

            groups, _ = page_groups_from_dir(
                root,
                canvas=(140, 192),
                resize=True,
                crop=True,
                facing_pages=False,
            )

            page = groups[1][0]
            self.assertEqual((page["width"], page["height"]), (1400, 1920))
            # The unpadded Page Flip source exposes the pre-resize crop shape.
            # It is already below the 512px preview box, so it remains 140:192;
            # retaining the physical page would have left it 160:192.
            self.assertEqual(page["thumb_size"], (140, 192))

    def test_a_crop_box_from_a_different_image_size_is_ignored(self):
        # The page changed under the sidecar; cropping to the stale box would
        # cut the art.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, custom_crops={
                "Chapter 1/001.webp": {
                    "left": 10, "top": 20, "right": 49, "bottom": 69,
                    "width": 999, "height": 999,
                },
            })
            self.assertEqual((groups[1][0]["width"], groups[1][0]["height"]), (60, 90))

    def test_a_custom_crop_page_is_not_cropped_twice(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(
                root,
                crop=True,
                custom_crops={
                    "Chapter 1/001.webp": {
                        "left": 0, "top": 0, "right": 29, "bottom": 89,
                        "width": 60, "height": 90,
                    },
                },
            )
            # The automatic crop would have trimmed this flat-colour page to
            # nothing; the box is what decides the size.
            self.assertEqual((groups[1][0]["width"], groups[1][0]["height"]), (30, 90))

    def test_edit_ops_paint_over_the_page(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, edit_ops={
                "Chapter 1/001.webp": [
                    {"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20, "color": "#ffffff"},
                ],
            })
            self.assertPixel(groups[1][0], (5, 5), (255, 255, 255))
            # Outside the rectangle the art is untouched.
            self.assertNotEqual(self._open(groups[1][0]).getpixel((50, 80)), (255, 255, 255))

    def test_a_brush_stroke_is_painted_along_its_points(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, edit_ops={
                "Chapter 1/001.webp": [
                    {"type": "brush", "points": [[10, 10], [10, 70]],
                     "size": 8, "color": "#ffffff"},
                ],
            })
            self.assertPixel(groups[1][0], (10, 40), (255, 255, 255))

    def test_edit_ops_use_the_original_coordinates(self):
        # Painting has to happen before anything trims the page, or the boxes
        # the user drew land somewhere else.  Painting at x=35 and then keeping
        # only x>=30 leaves the paint near the left edge; had the op run after
        # the crop it would have fallen off a 30px-wide page entirely.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(
                root,
                custom_crops={"Chapter 1/001.webp": {
                    "left": 30, "top": 0, "right": 59, "bottom": 89,
                    "width": 60, "height": 90,
                }},
                edit_ops={"Chapter 1/001.webp": [
                    {"type": "rect", "x": 35, "y": 10, "w": 10, "h": 10, "color": "#ffffff"},
                ]},
            )
            self.assertEqual((groups[1][0]["width"], groups[1][0]["height"]), (30, 90))
            self.assertPixel(groups[1][0], (10, 15), (255, 255, 255))
            self.assertPixel(groups[1][0], (25, 60), (200, 30, 30))

    def test_extra_margin_grows_the_page(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, extra_margin={
                "Chapter 1/001.webp": {"top": 5, "bottom": 5, "left": 10, "right": 10},
            })
            self.assertEqual((groups[1][0]["width"], groups[1][0]["height"]), (80, 100))
            self.assertPixel(groups[1][0], (2, 2), (255, 255, 255))

    def test_extra_margin_takes_the_colour_it_was_given(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, extra_margin={
                "Chapter 1/001.webp": {"left": 10, "color": "#000"},
            })
            self.assertPixel(groups[1][0], (2, 45), (0, 0, 0))

    def test_an_empty_margin_entry_changes_nothing(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, extra_margin={
                "Chapter 1/001.webp": {"top": 0, "bottom": 0, "left": 0, "right": 0},
            })
            self.assertEqual((groups[1][0]["width"], groups[1][0]["height"]), (60, 90))

    def test_a_margin_is_added_after_the_crop_not_before_it(self):
        # Otherwise the crop eats the margin that was just added.  The crop box
        # is checked against the image size it was picked on, so a margin added
        # first would invalidate it and the page would come out 70 wide.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(
                root,
                custom_crops={"Chapter 1/001.webp": {
                    "left": 0, "top": 0, "right": 29, "bottom": 89,
                    "width": 60, "height": 90,
                }},
                extra_margin={"Chapter 1/001.webp": {"left": 10}},
            )
            self.assertEqual((groups[1][0]["width"], groups[1][0]["height"]), (40, 90))

    def test_a_margin_can_turn_a_page_into_a_spread(self):
        # The split decision has to be taken on the page as it will be shipped.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "001.webp"), (1000, 1000))
            groups, _ = page_groups_from_dir(
                root,
                canvas=(1272, 1696),
                extra_margin={"Chapter 1/001.webp": {"left": 300, "right": 300}},
            )
            # 1600x1000 is 1.6 -- inside the band KCC bisects.
            self.assertEqual(len(groups[1]), 2)

    def test_an_untouched_page_keeps_its_original_bytes(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            path = os.path.join(root, "Chapter 1", "001.webp")
            self._image(path, (60, 90), fmt="JPEG")
            with open(path, "rb") as f:
                original = f.read()
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696))
            self.assertEqual(groups[1][0]["data"], original)

    def test_grayscale_strips_the_colour_out_of_every_page(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, grayscale=True)
            red, green, blue = self.assertPixelChannels(groups[1][0], (30, 30))
            self.assertEqual((red, green), (red, red))
            self.assertEqual(blue, red)

    def test_colour_survives_when_grayscale_is_off(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, grayscale=False)
            red, _, blue = self.assertPixelChannels(groups[1][0], (30, 30))
            self.assertGreater(red - blue, 60)

    def test_png_output_is_written_as_png(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, page_format="png")
            self.assertEqual(groups[1][0]["data"][:4], b"\x89PNG")
            # Even the JPEG cover is re-encoded, as KCC re-encodes everything.
            self.assertEqual(groups[0][0]["data"][:4], b"\x89PNG")

    def test_a_png_source_becomes_jpeg_by_default(self):
        # KCC converts everything to JPEG; leaving a PNG in place is what made
        # kfxlib warn "unexpected PNG".
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "004.png"), (60, 90))
            groups, _ = page_groups_from_dir(root)
            self.assertTrue(all(p["data"][:2] == b"\xff\xd8" for g in groups for p in g))

    def test_mozjpeg_produces_a_smaller_jpeg(self):
        from maic._kfx_native import page_groups_from_dir

        try:
            import mozjpeg_lossless_optimization  # noqa: F401
        except ImportError:
            self.skipTest("mozjpeg_lossless_optimization not installed")

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "001.webp"), (600, 900))
            plain, _ = page_groups_from_dir(root)
            packed, _ = page_groups_from_dir(root, mozjpeg=True)
            self.assertEqual(packed[1][0]["data"][:2], b"\xff\xd8")
            self.assertLess(len(packed[1][0]["data"]), len(plain[1][0]["data"]))

    def test_mozjpeg_repacks_the_cover_too_without_touching_its_pixels(self):
        # The cover ships as the file it came from, so nothing ever re-encoded
        # it -- but the repack is lossless, and it is the largest single image
        # in the book.
        try:
            import mozjpeg_lossless_optimization  # noqa: F401
        except ImportError:
            self.skipTest("mozjpeg_lossless_optimization not installed")

        import io

        from PIL import Image

        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            noise = Image.effect_noise((400, 600), 40).convert("RGB")
            noise.save(os.path.join(root, "cover.jpg"), quality=85)

            plain, _ = page_groups_from_dir(root)
            packed, _ = page_groups_from_dir(root, mozjpeg=True)
            self.assertLess(len(packed[0][0]["data"]), len(plain[0][0]["data"]))
            with Image.open(io.BytesIO(plain[0][0]["data"])) as before, \
                    Image.open(io.BytesIO(packed[0][0]["data"])) as after:
                self.assertEqual(before.tobytes(), after.tobytes())

    def test_the_preview_is_built_from_the_page_before_it_is_padded(self):
        # The Page Flip strip frames each preview, so the white a padded page
        # carries reads there as the preview failing to fill its box.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696), resize=True)
            page = groups[1][0]
            self.assertEqual((page["width"], page["height"]), (1400, 1920))
            self.assertIn("thumb_data", page)
            art = self._open({"data": page["thumb_data"]})
            self.assertAlmostEqual(art.width / art.height, 60 / 90, places=2)

    def test_the_preview_is_kept_at_preview_size_not_as_a_second_full_page(self):
        # It used to be stashed full size and re-encoded in the generator, which
        # cost a JPEG round trip per page and held the whole book twice in RAM.
        from maic._kfx_native import _THUMB_BOX, page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696), resize=True)
            page = groups[1][0]
            art = self._open({"data": page["thumb_data"]})
            self.assertLessEqual(max(art.size), _THUMB_BOX[0])
            self.assertEqual(page["thumb_size"], art.size)
            self.assertLess(len(page["thumb_data"]), len(page["data"]))

    def test_a_preview_is_512_px_on_its_long_side(self):
        # The box every store book uses.  What it costs is taken out of the
        # quality instead, which the strip hides at the size it draws.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "001.webp"), (900, 1350))
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696), resize=True)
            self.assertEqual(groups[1][0]["thumb_size"], (341, 512))

    def test_the_preview_is_cut_from_the_art_itself_not_from_a_re_encode(self):
        # Downscaling the page image directly is what the generator would have
        # produced from a lossless copy of it, and skips one lossy generation.
        from maic._kfx_native import _thumbnail_from_image, page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "001.webp"), (900, 1350))
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696), resize=True)
            page = groups[1][0]

            from PIL import Image

            with Image.open(os.path.join(root, "Chapter 1", "001.webp")) as source:
                expected, width, height = _thumbnail_from_image(source)
            self.assertEqual(page["thumb_size"], (width, height))
            self.assertEqual(page["thumb_data"], expected)

    def test_a_page_that_needed_no_padding_carries_no_separate_preview(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            # Exactly the render canvas, so there is nothing to pad.
            self._image(os.path.join(root, "Chapter 1", "001.webp"), (1400, 1920))
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696), resize=True)
            self.assertNotIn("thumb_data", groups[1][0])

    def test_spread_halves_still_preview_themselves(self):
        # They are contained, never padded, so there is nothing to keep back.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            self._image(os.path.join(root, "Chapter 1", "003.webp"), (1918, 1400))
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696), resize=True)
            self.assertTrue(all("thumb_data" not in p for p in groups[3]))

    def test_a_source_with_no_images_is_reported_not_guessed(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                page_groups_from_dir(root)


class NativeSourceBlockerTests(unittest.TestCase):
    def test_zip_and_cbz_chapters_stay_on_the_native_path(self):
        from maic.routes_convert import _native_source_blocker

        with tempfile.TemporaryDirectory() as root:
            _touch(os.path.join(root, "Chapter 1.zip"))
            _touch(os.path.join(root, "Chapter 2.cbz"))
            self.assertEqual(_native_source_blocker(root, {}), "")

    def test_unsupported_archived_chapter_still_falls_back(self):
        from maic.routes_convert import _native_source_blocker

        with tempfile.TemporaryDirectory() as root:
            _touch(os.path.join(root, "Chapter 1.rar"))
            self.assertIn("archived chapter", _native_source_blocker(root, {}))


def _page(width=600, height=900, rel="p.jpg"):
    return {"width": width, "height": height, "rel": rel, "data": b"", "path": rel}


class FacingPagesTests(unittest.TestCase):
    """Two portrait pages to a section, which is what the device shows side by side.

    The KPR path merges pages into pairs after the fact; the native builder
    already draws a two-page group as a facing spread, so here the pairing is
    decided while the groups are still being assembled.
    """

    def test_adjacent_portrait_pages_become_one_section(self):
        from maic._kfx_native import pair_facing_pages

        groups = [[_page(rel="cover")]] + [[_page(rel="p%d" % i)] for i in range(4)]
        paired, _ = pair_facing_pages(groups, [])
        self.assertEqual([len(g) for g in paired], [1, 2, 2])
        self.assertEqual([p["rel"] for p in paired[1]], ["p0", "p1"])

    def test_the_cover_is_never_paired(self):
        from maic._kfx_native import pair_facing_pages

        groups = [[_page(rel="cover")], [_page(rel="p0")], [_page(rel="p1")]]
        paired, _ = pair_facing_pages(groups, [])
        self.assertEqual([p["rel"] for p in paired[0]], ["cover"])
        self.assertEqual(len(paired[1]), 2)

    def test_a_real_spread_is_left_alone_and_breaks_the_run(self):
        from maic._kfx_native import pair_facing_pages

        groups = [
            [_page(rel="cover")],
            [_page(rel="a")],
            [_page(rel="s1"), _page(rel="s2")],   # a bisected spread
            [_page(rel="b")],
            [_page(rel="c")],
        ]
        paired, _ = pair_facing_pages(groups, [])
        self.assertEqual([[p["rel"] for p in g] for g in paired],
                         [["cover"], ["a"], ["s1", "s2"], ["b", "c"]])

    def test_a_landscape_page_stays_on_its_own(self):
        from maic._kfx_native import pair_facing_pages

        groups = [
            [_page(rel="cover")],
            [_page(rel="a")],
            [_page(1400, 900, "wide")],
            [_page(rel="b")],
            [_page(rel="c")],
        ]
        paired, _ = pair_facing_pages(groups, [])
        self.assertEqual([[p["rel"] for p in g] for g in paired],
                         [["cover"], ["a"], ["wide"], ["b", "c"]])

    def test_an_odd_page_at_the_end_of_a_run_stays_single(self):
        from maic._kfx_native import pair_facing_pages

        groups = [[_page(rel="cover")]] + [[_page(rel="p%d" % i)] for i in range(3)]
        paired, _ = pair_facing_pages(groups, [])
        self.assertEqual([len(g) for g in paired], [1, 2, 1])

    def test_a_real_spread_decides_where_an_odd_page_falls(self):
        from maic._kfx_native import pair_facing_pages

        # The bisected spread is the source's own record of where a printed
        # spread falls, so the pages running into it must pair the way the
        # paper did.  Leaving the odd page at the end of the run instead --
        # right against the spread -- shifts every pair before it by one.
        groups = [
            [_page(rel="cover")],
            [_page(rel="a")],
            [_page(rel="b")],
            [_page(rel="c")],
            [_page(rel="s1"), _page(rel="s2")],
        ]
        paired, _ = pair_facing_pages(groups, [])
        self.assertEqual([[p["rel"] for p in g] for g in paired],
                         [["cover"], ["a"], ["b", "c"], ["s1", "s2"]])

    def test_a_chapter_opening_does_not_break_a_pair(self):
        from maic._kfx_native import pair_facing_pages

        # Three pages of one chapter, three of the next, and then a bisected
        # spread.  The pairing runs straight through the break: cutting the run
        # there would leave a page over on each side of it and put the spread
        # out of step with the paper.
        groups = [[_page(rel="cover")]] + [[_page(rel=name)] for name in "abcdef"]
        groups.append([_page(rel="s1"), _page(rel="s2")])
        paired, toc = pair_facing_pages(groups, [(4, "Chapter 2")])
        self.assertEqual([[p["rel"] for p in g] for g in paired],
                         [["cover"], ["a", "b"], ["c", "d"], ["e", "f"],
                          ["s1", "s2"]])
        self.assertEqual(toc, [(4, "Chapter 2")])

    def test_a_chapter_that_paired_across_still_names_its_own_page(self):
        from maic._kfx_native import pair_facing_pages

        # The same book as above, read through the entry rather than its
        # number: "d" opens the chapter and shares a pair with "c".  An entry
        # naming the pair names "c", and the reader opens a page short of the
        # chapter -- which is the bug this keying exists to avoid.
        groups = [[_page(rel="cover")]] + [[_page(rel=name)] for name in "abcdef"]
        groups.append([_page(rel="s1"), _page(rel="s2")])
        paired, toc = pair_facing_pages(groups, [(4, "Chapter 2")])
        flat = [p["rel"] for g in paired for p in g]
        self.assertEqual([flat[index] for index, _ in toc], ["d"])

    def test_a_chapter_opening_does_not_claim_a_pair_of_its_own(self):
        from maic._kfx_native import pair_facing_pages

        # The pages the source itself paired are the only thing worth keeping
        # in step with. A chapter that opens mid-pair shares one with the page
        # before it rather than cutting the run and leaving that page alone on
        # a screen.
        groups = [[_page(rel="cover")]] + [[_page(rel=name)] for name in "abcde"]

        paired, toc = pair_facing_pages(groups, [(2, "Chapter 2")])

        self.assertEqual([[p["rel"] for p in g] for g in paired],
                         [["cover"], ["a", "b"], ["c", "d"], ["e"]])
        self.assertEqual(toc, [(2, "Chapter 2")])

    def test_the_table_of_contents_keeps_naming_the_same_pages(self):
        from maic._kfx_native import pair_facing_pages

        # Pairing regroups pages without reordering or dropping any, so a page
        # keeps the number it came in with whatever section it ends up in.
        groups = [[_page(rel="cover")]] + [[_page(rel="p%d" % i)] for i in range(6)]
        paired, toc = pair_facing_pages(groups, [(1, "One"), (5, "Two")])
        self.assertEqual([[p["rel"] for p in g] for g in paired],
                         [["cover"], ["p0", "p1"], ["p2", "p3"], ["p4", "p5"]])
        flat = [p["rel"] for g in paired for p in g]
        self.assertEqual([flat[index] for index, _ in toc], ["p0", "p4"])
        self.assertEqual(toc, [(1, "One"), (5, "Two")])

    def test_pairing_keeps_every_page_and_their_order(self):
        from maic._kfx_native import pair_facing_pages

        groups = [[_page(rel="cover")]] + [[_page(rel="p%d" % i)] for i in range(9)]
        paired, _ = pair_facing_pages(groups, [])
        flat = [p["rel"] for g in paired for p in g]
        self.assertEqual(flat, ["cover"] + ["p%d" % i for i in range(9)])


class FacingPagesWiringTests(unittest.TestCase):
    def _image(self, path, size):
        from PIL import Image

        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new("RGB", size, (200, 200, 200)).save(path)

    def test_a_folder_comes_back_paired_when_asked(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "cover.jpg"), (40, 60))
            for name in ("001", "002", "003", "004"):
                self._image(os.path.join(root, "Chapter 1", name + ".jpg"), (60, 90))
            groups, toc = page_groups_from_dir(root, facing_pages=True)
            self.assertEqual([len(g) for g in groups], [1, 2, 2])
            pages = sum(len(g) for g in groups)
            self.assertTrue(all(index < pages for index, _ in toc), toc)

    def test_force_preview_never_touches_portrait_pages_paired_later(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            first = os.path.join(root, "Chapter 1", "001.jpg")
            second = os.path.join(root, "Chapter 1", "002.jpg")
            self._image(os.path.join(root, "cover.jpg"), (40, 60))
            self._image(first, (60, 90))
            self._image(second, (60, 90))
            with open(first, "rb") as handle:
                first_bytes = handle.read()
            with open(second, "rb") as handle:
                second_bytes = handle.read()

            groups, _ = page_groups_from_dir(
                root, facing_pages=True, force_spread_preview=True
            )

            self.assertEqual([len(group) for group in groups], [1, 2])
            self.assertEqual(groups[1][0]["data"], first_bytes)
            self.assertEqual(groups[1][1]["data"], second_bytes)

    def test_the_default_is_still_one_page_to_a_section(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "cover.jpg"), (40, 60))
            for name in ("001", "002"):
                self._image(os.path.join(root, "Chapter 1", name + ".jpg"), (60, 90))
            groups, _ = page_groups_from_dir(root)
            self.assertEqual([len(g) for g in groups], [1, 1, 1])


class FacingPagesPayloadTests(unittest.TestCase):
    def test_the_option_arrives_as_a_boolean(self):
        from maic.convert_validation import validate_convert_start_payload

        ok, error = validate_convert_start_payload({"sources": ["x"], "facing_pages": True})
        self.assertTrue(ok, error)

    def test_anything_else_is_refused(self):
        from maic.convert_validation import validate_convert_start_payload

        ok, error = validate_convert_start_payload({"sources": ["x"], "facing_pages": "yes"})
        self.assertFalse(ok)
        self.assertIn("facing_pages", error)


class ForceSpreadPreviewPayloadTests(unittest.TestCase):
    def test_the_option_arrives_as_a_boolean(self):
        from maic.convert_validation import validate_convert_start_payload

        ok, error = validate_convert_start_payload(
            {"sources": ["x"], "force_spread_preview": True}
        )
        self.assertTrue(ok, error)

    def test_anything_else_is_refused(self):
        from maic.convert_validation import validate_convert_start_payload

        ok, error = validate_convert_start_payload(
            {"sources": ["x"], "force_spread_preview": "yes"}
        )
        self.assertFalse(ok)
        self.assertIn("force_spread_preview", error)

    def test_tri_state_mode_accepts_only_off_auto_and_always(self):
        from maic.convert_validation import validate_convert_start_payload

        for mode in (0, 1, 2):
            ok, error = validate_convert_start_payload(
                {"sources": ["x"], "spread_preview_mode": mode}
            )
            self.assertTrue(ok, error)
        for mode in (-1, 3, True):
            ok, error = validate_convert_start_payload(
                {"sources": ["x"], "spread_preview_mode": mode}
            )
            self.assertFalse(ok, mode)
            self.assertIn("spread_preview_mode", error)


class PagePreviewModeTests(unittest.TestCase):
    """What ``$214`` points at: a second blob, the page itself, or nothing.

    The preview is what the Page Flip strip draws, and in every store book it is
    a separate downscaled copy costing 8-17% of the book.  ``reuse`` and ``off``
    are the two ways to stop paying for it.
    """

    def _image(self, path, size=(60, 90)):
        from PIL import Image

        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new("RGB", size, (200, 30, 30)).save(path)

    def _book(self, mode, root):
        from maic._kfx_native import build_native_kfx_book, page_groups_from_dir

        self._image(os.path.join(root, "cover.jpg"), (40, 60))
        self._image(os.path.join(root, "Chapter 1", "001.jpg"))
        self._image(os.path.join(root, "Chapter 1", "002.jpg"))
        groups, _ = page_groups_from_dir(root)
        book = build_native_kfx_book(groups, title="T", thumbnails=mode)
        return book, [g[0]["eid"] for g in groups], groups[0][0]["eid"]

    def _entities(self, book):
        return {str(f.fid): f.value for f in book.fragments if str(f.ftype) == "$164"}

    def _features(self, book):
        for frag in book.fragments:
            if str(frag.ftype) == "$585":
                return [str(entry.get("$492")) for entry in frag.value["$590"]]
        return []

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_full_gives_every_page_a_preview_of_its_own(self):
        with tempfile.TemporaryDirectory() as root:
            book, eids, _ = self._book("full", root)
            entities = self._entities(book)
            for eid in eids:
                thumb = str(entities[str(eid)]["$214"])
                self.assertEqual(thumb, "%s-thumb" % eid)
                self.assertNotEqual(entities[thumb]["$165"], entities[str(eid)]["$165"])

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_cover_preview_is_written_at_full_quality(self):
        # It is the library tile and the standby screen, shown far larger than
        # the Page Flip strip ever shows a page, and there is one of it.
        import io

        from PIL import Image

        with tempfile.TemporaryDirectory() as root:
            book, eids, cover = self._book("full", root)
            entities = self._entities(book)
            blobs = {str(f.fid): bytes(f.value) for f in book.fragments if str(f.ftype) == "$417"}

            def quantization(eid):
                thumb = entities[str(entities[str(eid)]["$214"])]
                with Image.open(io.BytesIO(blobs[str(thumb["$165"])])) as img:
                    return max(max(table) for table in img.quantization.values())

            self.assertEqual(quantization(cover), 1)
            page = [e for e in eids if e != cover][0]
            self.assertGreater(quantization(page), 1)

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_reuse_points_a_page_at_itself_and_stores_nothing_extra(self):
        with tempfile.TemporaryDirectory() as root:
            book, eids, cover = self._book("reuse", root)
            entities = self._entities(book)
            for eid in eids:
                if eid == cover:
                    continue
                self.assertEqual(str(entities[str(eid)]["$214"]), str(eid))
            extra = [fid for fid in entities if fid.endswith("-thumb")]
            self.assertEqual(extra, ["%s-thumb" % cover], extra)

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_off_leaves_a_page_with_no_preview_at_all(self):
        with tempfile.TemporaryDirectory() as root:
            book, eids, cover = self._book("off", root)
            entities = self._entities(book)
            for eid in eids:
                if eid == cover:
                    continue
                self.assertNotIn("$214", entities[str(eid)])

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_cover_keeps_its_own_preview_whatever_the_mode(self):
        # It feeds the library grid and the standby screen, not the Page Flip
        # strip, so the modes leave it alone.
        for mode in ("reuse", "off"):
            with tempfile.TemporaryDirectory() as root:
                book, _, cover = self._book(mode, root)
                entities = self._entities(book)
                thumb = str(entities[str(cover)].get("$214", ""))
                self.assertEqual(thumb, "%s-thumb" % cover, mode)
                self.assertNotEqual(entities[thumb]["$165"], entities[str(cover)]["$165"])

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_feature_is_declared_only_while_pages_carry_previews(self):
        with tempfile.TemporaryDirectory() as root:
            for mode in ("full", "reuse"):
                book, _, _ = self._book(mode, os.path.join(root, mode))
                self.assertIn("yj_thumbnails_present", self._features(book), mode)
            book, _, _ = self._book("off", os.path.join(root, "off"))
            self.assertNotIn("yj_thumbnails_present", self._features(book))

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_old_boolean_still_says_which_mode(self):
        with tempfile.TemporaryDirectory() as root:
            on, eids, cover = self._book(True, os.path.join(root, "on"))
            off, off_eids, off_cover = self._book(False, os.path.join(root, "off"))
            page = [e for e in eids if e != cover][0]
            self.assertIn("$214", self._entities(on)[str(page)])
            off_page = [e for e in off_eids if e != off_cover][0]
            self.assertNotIn("$214", self._entities(off)[str(off_page)])


class PagePreviewShapeTests(unittest.TestCase):
    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_a_preview_keeps_the_shape_of_its_art_by_default(self):
        # The strip letterboxes a preview into its slot instead of stretching it
        # -- confirmed on device -- so padding one out to the canvas shape would
        # only bake white into it.
        import io
        import os
        import tempfile

        from PIL import Image

        from maic._kfx_native import build_native_kfx_book, page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "Chapter 1"))
            Image.new("RGB", (40, 60), (10, 10, 10)).save(os.path.join(root, "cover.jpg"))
            Image.new("RGB", (600, 1000), (200, 30, 30)).save(
                os.path.join(root, "Chapter 1", "001.jpg"))
            groups, _ = page_groups_from_dir(root)
            book = build_native_kfx_book(
                groups, title="T", image_fit="contain", canvas=(1272, 1696))

            entities = {str(f.fid): f.value for f in book.fragments if str(f.ftype) == "$164"}
            raw = {str(f.fid): bytes(f.value) for f in book.fragments if str(f.ftype) == "$417"}
            page = groups[1][0]["eid"]
            thumb = entities[str(entities[str(page)]["$214"])]
            with Image.open(io.BytesIO(raw[str(thumb["$165"])])) as preview:
                self.assertAlmostEqual(preview.width / preview.height, 600 / 1000, places=2)


class RenderCanvasWiringTests(unittest.TestCase):
    def test_wide_spread_halves_cannot_enlarge_the_standalone_canvas(self):
        from maic._kfx_native import _content_canvas

        groups = [
            [dict(width=3024, height=4299)],
            [dict(width=1453, height=1920), dict(width=1453, height=1920)],
            [dict(width=1400, height=1920)],
        ]
        self.assertEqual(_content_canvas(groups), (1400, 1920))

    def test_content_canvas_falls_back_when_no_standalone_pages_exist(self):
        from maic._kfx_native import _content_canvas

        cover = [dict(width=1351, height=1920)]
        pair = [dict(width=1453, height=1920), dict(width=1453, height=1920)]
        self.assertEqual(_content_canvas([cover, pair]), (1453, 1920))
        self.assertEqual(_content_canvas([cover]), (1351, 1920))

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_wide_spread_keeps_its_size_without_letterboxing_the_next_page(self):
        from maic._kfx_native import (
            _content_canvas, build_native_kfx_book, page_groups_from_dir,
        )

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "cover.jpg"), (800, 1200))
            self._image(os.path.join(root, "001.jpg"), (2906, 1920))
            self._image(os.path.join(root, "002.jpg"), (1809, 2558))
            groups, _ = page_groups_from_dir(
                root, canvas=(1272, 1696), resize=True, resize_cover=True,
                facing_pages=True, crop=False)
            self.assertEqual([(p["width"], p["height"]) for p in groups[1]],
                             [(1453, 1920), (1453, 1920)])
            book = build_native_kfx_book(
                groups, title="Wide spread", image_fit="contain",
                canvas=_content_canvas(groups), thumbnails=False)

        styles = {str(f.fid): f.value for f in book.fragments if str(f.ftype) == "$157"}
        self.assertEqual((styles["sM"]["$56"], styles["sM"]["$57"]), (1400, 1920))
        layouts = [f.value for f in book.fragments if str(f.ftype) == "$259"]
        spread_nodes = layouts[1]["$146"]
        self.assertEqual([(n["$66"], n["$67"]) for n in spread_nodes],
                         [(1453, 1920), (1453, 1920)])
        page_node = layouts[2]["$146"][0]
        self.assertEqual((page_node["$66"], page_node["$67"]), (1400, 1920))

    def _image(self, path, size):
        from PIL import Image

        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new("RGB", size, (200, 200, 200)).save(path)

    def test_pages_are_rendered_above_the_screen(self):
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "cover.jpg"), (800, 1200))
            for name in ("001", "002"):
                self._image(os.path.join(root, "Chapter 1", name + ".jpg"), (900, 1350))
            groups, _ = page_groups_from_dir(
                root, canvas=(1272, 1696), resize=True, resize_cover=True,
                facing_pages=False)
            heights = {p["height"] for g in groups for p in g}
            self.assertEqual(heights, {1920}, heights)

    def test_a_large_cover_cannot_set_the_content_canvas(self):
        from maic._kfx_native import _content_canvas, page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "cover.jpg"), (3024, 4299))
            self._image(os.path.join(root, "Chapter 1", "001.jpg"), (900, 1350))
            groups, _ = page_groups_from_dir(
                root, canvas=(1272, 1696), resize=True, resize_cover=True,
                facing_pages=False)
            self.assertEqual((groups[0][0]["width"], groups[0][0]["height"]), (1351, 1920))
            self.assertEqual(_content_canvas(groups), (1400, 1920))

    def test_a_page_smaller_than_the_standard_is_brought_up_to_it(self):
        # Without this a small source stays below the screen and the device is
        # left enlarging it, which is the case the probes showed as dirty.
        from maic._kfx_native import page_groups_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._image(os.path.join(root, "cover.jpg"), (400, 600))
            self._image(os.path.join(root, "Chapter 1", "001.jpg"), (600, 900))
            groups, _ = page_groups_from_dir(root, canvas=(1272, 1696), resize=True,
                                             upscale=False, facing_pages=False)
            self.assertEqual(groups[1][0]["height"], 1920)


class RenderLogTests(unittest.TestCase):
    def test_the_log_says_what_the_pages_are_built_at(self):
        # The size is the fact worth logging.  The line used to end with "so
        # Stretch/Upscale does not apply", naming a lever this format greys out
        # in the first place -- the reader of the log cannot act on it.
        from maic._kfx_native import page_groups_from_dir

        from PIL import Image

        with tempfile.TemporaryDirectory() as root:
            for name, size in (("cover.jpg", (400, 600)), ("Chapter 1/001.jpg", (600, 900))):
                path = os.path.join(root, *name.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                Image.new("RGB", size, (200, 200, 200)).save(path)
            lines = []
            page_groups_from_dir(root, canvas=(1272, 1696), resize=True, log_fn=lines.append)
            said = [line for line in lines if "1400x1920" in line]
            self.assertTrue(said, lines)
            self.assertNotIn("Stretch", " ".join(lines))
            # What the device does with the page afterwards is its business.
            self.assertNotIn("1272x1696", said[0])


class SpreadResampleTests(unittest.TestCase):
    """A spread is brought to its final height before it is cut, not after.

    Resampling each half on its own leaves the edge at the cut interpolated
    against nothing, so the halves meet with a step the art never had.  Lifting
    the whole spread first keeps the sampling continuous across the fold: on two
    real spreads the step across the join fell from 22.5 to 18.2 and from 32.1
    to 26.0 grey levels.
    """

    def test_the_join_is_no_worse_than_cutting_the_lifted_spread(self):
        import io as _io

        import numpy as np
        from PIL import Image

        from maic._image_pipeline import split_spread
        from maic._kfx_native import _pages_from_file

        width, height, canvas = 1918, 1400, (1400, 1920)
        # High-frequency art: a smooth one is reproduced exactly either way, so
        # it would not tell the two orders apart.
        rng = np.random.default_rng(5)
        spread = Image.fromarray((rng.random((height, width)) * 255).astype("uint8"), "L")

        def join_step(first, second):
            a = np.asarray(first, np.float64)
            b = np.asarray(second, np.float64)
            return float(np.abs(b[:, -1] - a[:, 0]).mean())

        lifted = spread.resize((int(round(width * 1920 / height)), 1920),
                               Image.Resampling.LANCZOS)
        want = join_step(*split_spread(lifted, righttoleft=True))

        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "spread.png")
            spread.save(path)
            pages = _pages_from_file(path, "spread.png", canvas=canvas, resize=True,
                                     upscale=True, page_format="png")
        self.assertEqual(len(pages), 2)
        halves = [Image.open(_io.BytesIO(p["data"])).convert("L") for p in pages]
        self.assertEqual([h.size for h in halves], [(1315, 1920), (1315, 1920)])
        self.assertLessEqual(join_step(*halves), want * 1.05)


class CdeContentTypeTests(unittest.TestCase):
    """What a sideloaded book calls itself, which decides whether it gets a cover.

    With EBOK the device treats a sideloaded book as a store title and looks its
    cover art up in the content catalogue by ASIN.  For a book the account does
    not own that lookup fails and the library tile and the standby screen stay
    blank, even though the cover renders fine once the book is open.  Confirmed
    on device 2026-08-17, so nothing may quietly default to it.
    """

    def test_a_book_that_says_nothing_is_a_personal_document(self):
        from maic.routes_convert import _resolve_kfx_cde_type

        for unset in ("auto", "", None):
            self.assertEqual(_resolve_kfx_cde_type(unset), "PDOC", repr(unset))

    def test_asking_for_a_personal_document_gives_one(self):
        from maic.routes_convert import _resolve_kfx_cde_type

        self.assertEqual(_resolve_kfx_cde_type("pdoc"), "PDOC")

    def test_ebok_is_only_ever_chosen_on_purpose(self):
        from maic.routes_convert import _resolve_kfx_cde_type

        self.assertEqual(_resolve_kfx_cde_type("ebok"), "EBOK")
        self.assertEqual(_resolve_kfx_cde_type("EBOK"), "EBOK")

    def test_the_generator_and_the_route_agree_on_the_default(self):
        # The route passes a value on every build, so a different default here
        # silently overrides the one build_kfx_from_dir was given.
        import inspect

        from maic._kfx_native import build_kfx_from_dir
        from maic.routes_convert import _resolve_kfx_cde_type

        generator_default = inspect.signature(build_kfx_from_dir).parameters["cde_type"].default
        self.assertEqual(_resolve_kfx_cde_type("auto"), generator_default)



class KfxMozjpegTests(unittest.TestCase):
    """A KFX build never re-packs its JPEGs, however the caller asks.

    The KCC path already forces this ("KFX disables mozjpeg to preserve restart
    markers", kcc_patch.py); the native path let the option through, so the two
    routes produced different pages from the same source and the same checkbox.

    Measured on a page of a real volume: mozjpeg saves 3.9%, and costs both the
    restart markers and baseline coding -- it re-packs progressive.  Across the
    14 reference store books all 2018 JPEGs are baseline, none progressive, and
    every page image carries restart markers.
    """

    def _image(self, path, size):
        from PIL import Image

        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new("RGB", size, "white").save(path)

    def _tree(self, root):
        self._image(os.path.join(root, "cover.jpg"), (40, 60))
        for number in range(1, 4):
            self._image(os.path.join(root, "Chapter 1", "%03d.png" % number), (60, 90))

    def _build(self, root, name, **kwargs):
        from maic._kfx_native import build_kfx_from_dir

        out = os.path.join(root, name)
        build_kfx_from_dir(root, out, title="T", excluded=[], bookmarks=[],
                           nocrop=[], custom_crops={}, custom_splits={},
                           edit_ops={}, extra_margin={}, **kwargs)
        return out

    @staticmethod
    def _is_progressive(data):
        i = 2
        while i < len(data) - 1:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            if marker in (0xD9, 0xDA):
                return False
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return marker == 0xC2
            i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
        return False

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_asking_for_mozjpeg_changes_nothing_about_the_file(self):
        # The strongest statement available: the option is not merely softened
        # for KFX, it has no effect at all.
        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            asked = self._build(root, "asked.kfx", mozjpeg=True)
            plain = self._build(root, "plain.kfx", mozjpeg=False)
            with open(asked, "rb") as a, open(plain, "rb") as b:
                self.assertEqual(a.read(), b.read())

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_no_page_comes_out_progressive(self):
        from kfxlib import YJ_Book

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            book = YJ_Book(self._build(root, "out.kfx", mozjpeg=True))
            book.decode_book()
            kinds, seen = [], set()
            for fragment in book.fragments:
                if str(fragment.ftype) != "$417" or str(fragment.fid) in seen:
                    continue
                seen.add(str(fragment.fid))
                data = bytes(fragment.value)
                if data[:2] == b"\xff\xd8":
                    kinds.append(self._is_progressive(data))
        self.assertTrue(kinds, "the book carried no JPEG at all")
        self.assertEqual([k for k in kinds if k], [])

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_log_says_it_turned_the_option_off(self):
        # Nothing about the finished file shows the option was ignored, so the
        # build has to say so while it is happening.
        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            asked, quiet = [], []
            self._build(root, "a.kfx", mozjpeg=True, log_fn=asked.append)
            self._build(root, "b.kfx", mozjpeg=False, log_fn=quiet.append)
        # Naming the reason too, so the line cannot be satisfied by the cover
        # repack's own "COVER: mozjpeg ... bytes" progress message.
        said = [line for line in asked
                if "mozjpeg" in line.lower() and "restart" in line.lower()]
        self.assertTrue(said, asked[:5])
        self.assertEqual([line for line in quiet if "mozjpeg" in line.lower()], [])


class DocumentMaxIdTests(unittest.TestCase):
    """max_id in $538, which all 14 reference store KFX files carry.

    In the KDF an Amazon converter works from, max_id is the size of the single
    flat Ion symbol table the book is written against: kfxlib reads it that way
    when it opens a KPF, importing YJ_symbols with max_id minus the nine system
    symbols (kpf_container.py).  The number the store ships is that count taken
    before final packaging renumbers symbols, so it matches nothing measurable
    in the finished file -- measured 1508 against a 928-symbol table in
    B0BT3BH6K1, 1372 against 1670 in an Amazon conversion.  A native build has
    no KDF stage, so the count is taken once the table is final.  Nothing in
    kfxlib reads the field; this is structural fidelity, not behaviour.
    """

    def _image(self, path, size):
        from PIL import Image

        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new("RGB", size, "white").save(path)

    def _tree(self, root, pages=4):
        self._image(os.path.join(root, "cover.jpg"), (40, 60))
        for number in range(1, pages + 1):
            self._image(os.path.join(root, "Chapter 1", "%03d.png" % number), (60, 90))

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_document_states_the_size_of_its_symbol_table(self):
        from maic._kfx_native import (
            build_native_kfx_book,
            finalize_native_kfx_book,
            page_groups_from_dir,
        )

        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            groups, _ = page_groups_from_dir(root)
            book = build_native_kfx_book(groups, title="T", thumbnails=False)
            finalize_native_kfx_book(book)
            max_id = book.fragments.get("$538", first=True).value["max_id"]
            self.assertEqual(max_id, len(book.symtab.symbols))
        self.assertIsInstance(max_id, int)

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_the_size_still_describes_the_table_in_the_written_file(self):
        # The table is only final after check_symbol_table rebuilds it, so a
        # value taken while $538 is being built would describe a table that no
        # longer exists by the time the file is on disk.
        from kfxlib import YJ_Book

        from maic._kfx_native import build_kfx_from_dir

        with tempfile.TemporaryDirectory() as root:
            self._tree(root, pages=5)
            out = os.path.join(root, "out.kfx")
            build_kfx_from_dir(root, out, title="T", excluded=[], bookmarks=[],
                               nocrop=[], custom_crops={}, custom_splits={},
                               edit_ops={}, extra_margin={})
            book = YJ_Book(out)
            book.decode_book()
            max_id = book.fragments.get("$538", first=True).value["max_id"]
            self.assertEqual(max_id, len(book.symtab.symbols))

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_a_longer_book_needs_more_symbols_than_a_shorter_one(self):
        from maic._kfx_native import (
            build_native_kfx_book,
            finalize_native_kfx_book,
            page_groups_from_dir,
        )

        sizes = []
        for pages in (2, 12):
            with tempfile.TemporaryDirectory() as root:
                self._tree(root, pages=pages)
                groups, _ = page_groups_from_dir(root)
                book = build_native_kfx_book(groups, title="T", thumbnails=False)
                finalize_native_kfx_book(book)
                sizes.append(book.fragments.get("$538", first=True).value["max_id"])
        self.assertLess(sizes[0], sizes[1])


class PageListTests(unittest.TestCase):
    """The $237 nav container that makes a Kindle say Page and not Location.

    Measured against a MAiC EPUB that Send-to-Kindle converted (2026-08-23):
    Amazon builds exactly this from a book with no page list in it, and the
    book it produced also declares yj_double_page_spread -- so a page list and
    facing pairs do coexist, whatever kfxlib's own generator refuses to do.
    """

    def _image(self, path, size):
        from PIL import Image

        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new("RGB", size, "white").save(path)

    def _tree(self, root, pages=4):
        self._image(os.path.join(root, "cover.jpg"), (40, 60))
        for number in range(1, pages + 1):
            self._image(os.path.join(root, "Chapter 1", "%03d.png" % number), (60, 90))

    def _build(self, root, **kwargs):
        from maic._kfx_native import build_kfx_from_dir

        out = os.path.join(root, "out.kfx")
        build_kfx_from_dir(root, out, title="T", excluded=[], bookmarks=[],
                           nocrop=[], custom_crops={}, custom_splits={},
                           edit_ops={}, extra_margin={}, **kwargs)
        return out

    def _navs(self, path):
        from kfxlib import YJ_Book

        book = YJ_Book(path)
        book.decode_book()
        out = {}
        for fragment in book.fragments:
            if str(fragment.ftype) == "$391":
                out[str(fragment.value.get("$235"))] = fragment.value.get("$247") or []
        return book, out

    def _content_pids(self, book):
        pids = set()

        def walk(value):
            value = getattr(value, "value", value)
            if isinstance(value, dict):
                if isinstance(value.get("$155"), int):
                    pids.add(value["$155"])
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)

        for fragment in book.fragments:
            if str(fragment.ftype) in ("$259", "$260"):
                walk(fragment.value)
        return pids

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_a_page_list_is_written_beside_the_toc_and_the_landmarks(self):
        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            _book, navs = self._navs(self._build(root))
        self.assertIn("$237", navs)
        self.assertIn("$236", navs)

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_every_screen_in_the_book_is_numbered_including_the_cover(self):
        # Leaving the cover out is what Amazon's conversion does and it reads
        # as a bug on the device: the cover has no number, so the reader shows
        # "Location 1 of 160" there and "Page 1 of 159" on the next screen.
        with tempfile.TemporaryDirectory() as root:
            self._tree(root, pages=5)
            book, navs = self._navs(self._build(root))
            pages = sum(1 for f in book.fragments if str(f.ftype) == "$417")
        labels = [getattr(e, "value", e)["$241"]["$244"] for e in navs["$237"]]
        self.assertEqual(labels, ["1", "2", "3", "4", "5", "6"])
        # One entry per page image, thumbnails aside.
        self.assertEqual(len(labels), pages // 2)

    def test_page_one_is_the_cover_itself(self):
        with tempfile.TemporaryDirectory() as root:
            self._tree(root, pages=3)
            _book, navs = self._navs(self._build(root))
        first = getattr(navs["$237"][0], "value", navs["$237"][0])["$246"]["$155"]
        landmark = getattr(navs["$236"][0], "value", navs["$236"][0])["$246"]["$155"]
        # The cover landmark already names that node, so page one is it.
        self.assertEqual(first, landmark)

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_each_entry_points_at_a_content_node_that_exists(self):
        # page["eid"] names the image resource and resolves to nothing from a
        # nav entry; $246 navigates in the content-node pid space the TOC uses.
        # Both look like plausible values and only one of them works.
        with tempfile.TemporaryDirectory() as root:
            self._tree(root, pages=5)
            book, navs = self._navs(self._build(root))
            pids = self._content_pids(book)
        targets = [getattr(e, "value", e)["$246"]["$155"] for e in navs["$237"]]
        self.assertTrue(all(isinstance(t, int) for t in targets), targets[:3])
        self.assertEqual([t for t in targets if t not in pids], [])
        self.assertEqual(len(set(targets)), len(targets))
        self.assertEqual(targets, sorted(targets))

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_a_facing_pair_is_two_numbered_pages_in_one_section(self):
        # The whole reason the page list cannot reuse the TOC's per-section
        # pids: a spread is one section holding two pages, and each of them
        # gets a number of its own.
        with tempfile.TemporaryDirectory() as root:
            self._tree(root, pages=4)
            book, navs = self._navs(self._build(root, facing_pages=True))
            sections = sum(1 for f in book.fragments if str(f.ftype) == "$260")
        # Four content pages plus the cover.
        self.assertEqual(len(navs["$237"]), 5)
        self.assertLess(sections, 6)

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_a_chapter_on_the_far_half_of_a_pair_is_not_a_page_early(self):
        # Where a bisected spread's parity forces a chapter opening into the
        # second half of a facing pair, the section begins on the page before
        # the chapter.  The entry has to name the page, not the section, or the
        # reader menu opens the chapter one page short of it.
        from maic._kfx_native import build_native_kfx_book

        groups = [[_page(rel="cover")], [_page(rel="a"), _page(rel="b")]]
        book = build_native_kfx_book(groups, title="T", thumbnails=False,
                                     toc_entries=[(2, "Chapter 2")])
        navs = {}
        for fragment in book.fragments:
            if str(fragment.ftype) == "$391":
                navs[str(fragment.value.get("$235"))] = fragment.value.get("$247") or []
        chapter = getattr(navs["$212"][0], "value", navs["$212"][0])["$246"]["$155"]
        numbered = {getattr(e, "value", e)["$241"]["$244"]:
                    getattr(e, "value", e)["$246"]["$155"] for e in navs["$237"]}
        self.assertEqual(chapter, numbered["3"])
        self.assertNotEqual(chapter, numbered["2"])

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_it_can_be_turned_off(self):
        with tempfile.TemporaryDirectory() as root:
            self._tree(root)
            _book, navs = self._navs(self._build(root, page_list=False))
        self.assertNotIn("$237", navs)

    @unittest.skipUnless(_kfxlib_available(), "bundled kfxlib not importable")
    def test_kfxlib_still_finds_the_book_consistent(self):
        from kfxlib import set_logger

        problems = []

        class _Log:
            def info(self, message):
                pass

            def debug(self, message):
                pass

            def warning(self, message):
                problems.append("WARN %s" % message)

            def error(self, message):
                problems.append("ERROR %s" % message)

        with tempfile.TemporaryDirectory() as root:
            self._tree(root, pages=5)
            book, _navs = self._navs(self._build(root))
            set_logger(_Log())
            try:
                book.check_fragment_usage(rebuild=False)
                book.check_symbol_table(rebuild=False)
                book.check_position_and_location_maps()
            finally:
                set_logger(None)
        self.assertEqual(problems, [])

if __name__ == "__main__":
    unittest.main()
