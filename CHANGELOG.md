# Changelog

## Unreleased

- Recognize easily confused three-digit folios on clean outer margins below a panel rule, including the outside corners of spreads. Confirm them at multiple scales and restrict cleanup to their original box.

## 0.1.1 (2026-12-08)

### Highlights
- Kindle spreads: improved native KFX facing-page layout and preview handling. Auto uses a one-pixel match on dense, poorly aligned joins, preserves known good joins, and retains the separate fallback for deep-black folds.
- Crop and padding: preserve authentic gradients and screentone, center frames without extra padding when possible, and keep edge-to-edge artwork out of reconstructed margins. Ignore isolated scan marks at sheet edges.
- Scan cleanup: improved detection of printed page numbers across chapters and both sides of spreads, including detached folios and alternate scales. The Crop view marks candidates; Final shows the cleaned output.
- Native conversion: added a command-line workflow and combined KFX/MOBI output from one set of prepared pages. Sidecars can preserve source-checked replacements for specific rendered pages.
- Preview and metadata: improved loading and zoom behavior, and added chapter-name matching by volume and chapter order.
- Tests: added regression coverage for narrow spread joins, frame centering and scan-edge cleanup.

### Fixed
- Page-number cleanup now erases both numbers of a scanned spread. The
  detector kept only its most confident read, which is right on a single
  page -- a second read there is a stroke of the drawing -- but a spread is
  two pages, and the facing one kept its folio. On a landscape page the best
  read of the other half now goes too, provided it prints like the first:
  the same glyph height on the same baseline. With two finds the "not a
  number" teaching no longer pre-selects one; the wrong one is drawn by hand.
- The Crop preview no longer shows a found page number or watermark erased.
  The page image came back from the server with the spot already painted
  out, and the amber or blue mask was drawn over the erased spot, so the
  preview showed the removal twice. The Crop preview now asks for the
  original page (`erase_artifacts=0`) and marks the find with the mask
  alone; only the Final image shows it erased. The crop itself is still
  measured on the cleaned page.
- The crop no longer keeps a whole margin on account of a short scan mark on the
  sheet edge. A smear a few columns wide and a few dozen rows tall, sitting on
  the physical edge with blank paper between it and the panels, was too wide for
  the two-column streak rule and far too short to be a sheet-edge line, so it
  counted as content: on Berserk volume 1, chapter 2, page 145 the right margin
  stayed while the other three went, and on page 137 -- whose art bleeds off the
  other three sides -- the page came back untouched. A stroke hanging forty rows
  down from the top edge near a corner did the same to the right side of chapter
  1, page 003, 18 columns further in. A mark that reaches the sheet edge, goes
  no deeper than a few dozen lines and has nothing but paper around it on the
  page's side is now the scan's, not the page's, and goes with the margin.
- The crop now trims the bottom of a page whose background is black. Such a
  page is laid out the other way round -- black paper, white panels -- and the
  dark artwork inside the panels reads as background too, so every row breaks
  into short runs and none is ever wide enough to pass for a panel rule. The
  bottom edge asks for one whenever its own last row is faint, which an
  antialiased panel border always is, and with nothing to anchor to it kept the
  whole page: on Usuzumi-no-Hate volume 3, chapter 18, page 003 the top lost its
  116 rows of black and the bottom kept all 124 of them. It now falls back on
  the same test the top edge already had -- a faint last row closing a solid
  block of content is a real edge, a faint row with nothing behind it is dust --
  and the page comes out with the preserved 9 px on all four sides.
- A page close to the screen's own shape is now shrunk to the canvas rather than
  cropped to it, so the margin the MAiC crop preserved survives into the book.
  KCC centre-crops a page whose ratio is within 1.5% of the device's, to spare it
  a hairline border down one edge, and MAiC copied that. A page that lands in
  that band by chance was then scaled up past the canvas and had the overhang cut
  off both ends -- on Usuzumi-no-Hate volume 1, chapter 1 pages 011 and 012 came
  out with 4 and 1 px above and below, and 0 and 2, where the crop had kept 8 and
  the rest of the volume carries 9. Nothing showed it happening: the preview
  stops at the crop. Every page now reaches the canvas whole.
- A tall page that the crop turns into a spread is now shown cut down the middle
  rather than across it. The preview read the direction of the cut off the page
  as it sits on the paper, while the writers read it off the page they are about
  to cut -- and for a portrait page whose blank top and bottom the crop takes
  away, those are not the same page. That trimming is the whole reason such a
  page counts as a spread at all, so the preview bisected the untrimmed page
  horizontally and stood the top and bottom bands side by side. The direction now
  comes from the device, which is what settles it: a spread is a page lying the
  other way round from the screen, so on an upright Kindle it is always cut
  vertically. The book itself was always built from the right halves; only the
  preview disagreed.
- A bisected panorama now fits the preview instead of being cut off at both ends.
  The two halves hang from one height taken from the canvas, and their width
  follows from that height -- so for halves wider than they are tall, which is what
  No rotate makes of a panorama, the pair ran off the sides and the panes clipped
  the outer edges away. Zooming out never brought them back, because the clip
  rides inside the zoom. The height is now the smaller of what the canvas height
  and the canvas width allow, so the whole page stays on screen at any window
  size, and ordinary spreads keep the height they always had.
- The crop frame no longer slides off a spread once the preview is zoomed. Both
  halves of a spread are shown inside one box that the zoom scales, and the frame
  drawn over them was positioned from measurements taken off the screen -- already
  scaled once, then scaled a second time by that same box. The frame ended up
  larger than the page by exactly the zoom factor, which is why the masks, the
  MAiC guide and the split handle all drifted. The zoom is now divided back out of
  those measurements, so the frame holds the page at any zoom. Single pages were
  never affected: their overlay sits outside the zoomed box.
- KFX maic builds no longer default to EBOK. The device looks an EBOK's cover art
  up in the content catalogue by ASIN, and for a sideloaded book that lookup fails:
  the library tile and the standby screen stay blank while the cover still renders
  inside the book. The route now resolves anything but an explicit EBOK to PDOC,
  which is what the generator already defaulted to, and the UI starts on PDOC.
  The build log now also names the type it used, and says outright when an EBOK
  build will come out with a blank cover in the library.



### Added
- The chapter-name search understands pages that list chapters per volume.
  A short "Том N" heading on the page gives its number to the chapters under
  it -- trusted only once at least two such headings list chapters, so a
  volume dropdown above a plain list is not mistaken for one -- the panel
  reads the volume off the source folder's name (`Berserk-01` is volume 1)
  and pairs the source's chapter folders with that volume's chapters in
  order. A volume selector and a by-order / by-number toggle correct the
  guess without fetching the page again; `chapter_names.json` keeps chapter 1
  of every volume apart.
- Opening a source now marks its spreads No Crop. A wide page is cut in two, and
  the automatic crop then chases the ink of each half on its own -- the halves come
  back trimmed differently and stop meeting at the seam. So every page past the
  spread ratio is opted out of cropping the first time its source is opened. The
  sidecar records which pages that was done for, under a new `auto-no-crop` key, so
  a mark taken off by hand is never put back. Page shapes are read from image
  headers -- zip entries in-process, other archives through 7z, PDF pages from their
  own box -- and cached, so the pass runs behind a file list that is already on
  screen.
- The preview panel now splits pages by the rule of the format being built. It
  always asked KCC, which goes by the orientation alone plus its splitter
  tri-state, so for the three "maic" formats it showed two halves for a barely
  landscape page the build keeps whole, showed halves for a panorama the build
  turns, and read a splitter setting whose control is disabled for them. The
  preview request now says which pipeline will build the book, and the variants
  come from `spread_plan` -- the same function, thresholds and No rotate state the
  writers use.
- "No rotate" now reaches the native writers as well. A page past KCC's bisect
  threshold of 1.8 was turned sideways rather than cut, whatever the checkbox
  said -- the option only ever governed the KCC formats. With it on, MAiC builds
  bisect a panorama like any other spread, so nothing in the book asks the reader
  to tilt the device. It cuts through whatever sits at the middle, which is what
  the threshold exists to avoid; the choice is now the reader's.
- Page previews for the native KFX path are now a choice rather than a fixed cost.
  A page's preview is a second downscaled copy of it -- 6.7% of a MAiC build, 8-17%
  of every Amazon comic measured -- and the new tri-state control can instead point
  the page's `$214` at its own entity, so nothing extra is stored, or drop the
  preview altogether. The cover keeps a real one either way, since the library grid
  and the standby screen read it. All three modes pass kfxlib's checks; the two new
  ones are untested on a device, which is what they exist to answer.
- Page previews are cut straight off the page as the processing finishes, in
  the same 512 px box the store books use but at quality 30. They used to be
  stashed full size at quality 85 and re-encoded in the generator, which cost
  a JPEG generation per page and a second copy of the whole book in memory.
  Measured on a 187-page volume the previews fall from 7.20 MB to 4.31 MB --
  7.2% of the page bytes to 4.8%, against Amazon's 8-17% -- and take half the
  time to build. The box is what carries the small panels and the lettering;
  the quality is what the strip hides at the size it draws.
- mozJpeg now reaches the cover as well. Nothing re-encodes the cover -- it is
  shipped as the file it came from -- so the repack every other page gets on the
  way out never touched the largest single image in the book: 390 KB down to
  331 KB on the volume measured, with the pixels bit for bit the same.
- The Page Flip strip letterboxes a preview into its slot rather than stretching
  it -- confirmed on device with a book whose pages are padded to 1440x1920 while
  their previews keep 28 shapes of their own. Previews are therefore left at the
  shape of the art, which is now also what the generator defaults to; the note
  claiming the opposite is corrected in the research document.
- The cover is left exactly as it came: no crop, no upscale, no resize. It is the
  library tile as much as a page, and whatever reduction it needs to be shown the
  device does better than the converter can.
- The model pass is now MangaJaNai upscaling rather than 1x JPEG restoration. Pages
  are lifted to the render height by a model trained for their own source height,
  one of seven, instead of by a resample that costs a quarter of the linework's
  sharpness. Measured on a real volume: edge energy 10.9 without it, 17.5 with it,
  against 15.5 in the source. Models by the-database, CC BY-NC 4.0, fetched on
  first use.
- A facing spread is brought to its final height before it is bisected, not after.
  Resampling each half on its own left the edge at the cut interpolated against
  nothing, so the halves met with a step the art never had: on two real spreads it
  falls from 22.5 to 18.2 and from 32.1 to 26.0 grey levels.
- KFX maic renders pages 1920 px tall and leaves the last reduction to the device,
  instead of delivering them at the panel size. That is how every Amazon comic
  measured is built, and it is what removes the grey dither the paper showed on
  device -- confirmed with probe builds at 1280x1920 and 1440x1920.
- Facing pages for the native KFX path: two portrait pages to a section, so a
  landscape screen shows a spread instead of one page centred in it. On by default,
  matching the KFX path through Kindle Previewer. Chapters open a fresh pair, and
  the cover, bisected spreads and landscape pages are left alone.
- JPEG artifact cleanup for the native KFX path: an optional tri-state option
  (off / auto / always) that restores compressed source pages with the 1x-MangaJPEG
  HQ and LQ models by Bunzero++ (CC-BY-NC-SA-4.0). The model is chosen per page from
  the quality the file's own quantization tables were written at, so in "auto" a page
  that needs nothing is never even decoded. Weights are fetched on first use into
  `models/` and are not shipped with MAiC. A restored page also has its white point
  set at 245, which is what clears the grey halo JPEG leaves beside black linework:
  26% of that zone was not clean white before the pass, 12% after.
- Added installer pipeline for a single Windows `setup.exe` with runtime profile choice:
  - Inno Setup script `installer/setup.iss`
  - post-install runtime bootstrap scripts `installer/postinstall.cmd` and `installer/install_runtime.ps1`
  - builder entrypoint `build_setup.bat`
- Added installer UX enhancements:
  - branded setup icon and wizard images sourced from project assets,
  - GPU mode free-space guard in runtime bootstrap (`8 GB` minimum),
  - post-install logging to `{app}\install.log` and an installer error page with `Open install.log`.
- Added production-style release pipeline with prebuilt runtime installers (no target-machine `venv`/`pip`):
  - runtime builder: `tools/build_runtime.ps1`
  - separate installers: `installer/setup_cpu.iss`, `installer/setup_gpu.iss`
  - release entrypoint: `build_release.bat` (`cpu` / `gpu`)
- System refactor roadmap and project documentation skeleton.
- Russian roadmap mirror `docs/roadmap-ru.md` maintained in parallel with `docs/roadmap.md`.
- Roadmap RU HTML renderer script `tools/render_roadmap_ru.py` and generated view `docs/roadmap-ru.html`.
- Baseline quality tooling configuration (pytest, ruff, black, mypy, pre-commit).
- Initial unit and integration tests scaffolding.
- Additional integration tests for extracted core routes (`/api/langs`, `/api/file-mtimes`).
- Integration tests for extracted cleaning routes (`/api/clean`, `/api/scan-folder`).
- Integration tests for extracted batch/train routes (`/api/batch/status`, `/api/train/stop`).
- Integration tests for extracted metadata routes (`/api/crop-sidecar/load`, `/api/presets/list`).
- Integration tests for invalid numeric inputs on core/batch/train routes.
- Integration tests for unified error contract (`error_obj`) on core and batch routes.
- Integration tests for unified error contract on cleaning and metadata routes.
- Centralized API error code registry in `maic/error_codes.py`.

### Changed
- Improved KFX post-processing for split spreads: explicit facing-page pairs now mark spread halves reliably, fallback half detection is more tolerant, and TOC targets are rewritten after layout normalization when wrapper PIDs change.
- Hardened KCC runtime patching: preserve-margin CLI options are added only when missing, KCC builds without `Cover.save_to_epub` are handled safely, MOBI cover handling uses KCC's native first-page flow, credits NoCrop is preserved after reinsertion, and TOC remapping stays within the source chapter directory.
- Updated the `kindlemanga.ru` conversion preset for KFX on Kindle Paperwhite 12 with separate horizontal/vertical preserved margins, e-book document type, auto-balance defaults, Russian volume prefix, and chunking disabled.
- Improved convert output tracking so files produced during a run are collected immediately after successful conversion and are identified by conversion start time instead of a fixed recent-file window.
- Adjusted ComicInfo-derived titles to separate the volume suffix with a comma while preserving the original volume number formatting.
- Improved convert sidebar behavior for multiple sources with a scrollable source list and stable file-tree sizing.
- Improved convert bookmark handling: manual chapter bookmarks now demote same-folder auto bookmarks, ComicInfo chapter starts prefer manual and included-page bookmarks, and legacy sidecar auto-bookmark detection only treats first-in-folder pages as automatic.
- Continued R3 convert import hygiene: moved non-lazy shutil import in maic/routes_convert.py from route-local scope to module-level import.
- Continued R3 observability: added structured logging baseline in convert worker path (component, phase, source, index, total).
- Continued R3 observability: unified structured log helper usage across convert/batch/train pathways via maic/log_context.py (component, phase, optional per-item fields).
- Continued R3 convert hardening: added integration regression test for `/api/convert/status` snapshot consistency under concurrent progress/log/output updates.
- Continued R3 observability: added per-run convert `job_id` propagation in structured logs and unit coverage for `_log_convert_event` context forwarding.
- Fixed mojibake/encoding artifacts in source-picker labels (`maic/routes_cleaning.py`) and normalized corrupted frontend comments in `maic/static/frontend.js`.
- Started `R4` frontend modularity split: extracted shared bootstrap helpers to `maic/static/frontend_bootstrap.js`, wired `maic/static/index.html` to load it before `frontend.js`, and added static integration coverage.
- Continued `R4` frontend modularity split: extracted shared fetch wrappers to `maic/static/frontend_api.js`, updated script wiring order in `maic/static/index.html`, and extended static integration coverage.
- Continued `R4` frontend modularity split: extracted shared DOM helper utilities (`$`, `h`) to `maic/static/frontend_ui.js`, updated script wiring order in `maic/static/index.html`, and extended static integration coverage.
- Fixed Windows installed-app write permissions by moving runtime data/model directory from install path to user-writable app data (`LOCALAPPDATA/MangaAICleaner/yolo`, override via `MAIC_DATA_DIR`).
- Updated `start.bat` Python selection logic to prefer the highest available `Python 3.x` via `py -3` and automatically recreate `venv` when it is broken or built with a different Python minor version.
- Reduced installer payload in `installer/setup.iss` by switching from repo-wide include to explicit runtime file whitelist (excluding local venv/cache/test artifacts).
- Updated `build_setup.bat` to build from a filtered staging directory (`installer/_stage`) so `setup.exe` does not include `__pycache__`, `.pyc`, `.git`, or `.github` artifacts.
- Improved installer UX during post-install runtime setup:
  - added in-wizard runtime progress page,
  - live status text is read from `install.log` while setup is running.
- Refactored `maic/training.py` to use a shared YOLO training runner helper for `start_training` and `start_finetune`.
- Refactored `maic/routes_cleaning.py` `/api/scan-folder` flow into module-level helper functions to reduce route-level complexity while preserving behavior.
- Continued `R2` cleaning refactor: extracted `/api/clean-path` output resolution and archive repack/finalization logic into module-level helpers in `maic/routes_cleaning.py`, keeping the route as a thinner HTTP adapter.
- Continued `R2` cleaning import hygiene: moved non-lazy `subprocess` usage in browse-source flow from route-local scope to module-level import in `maic/routes_cleaning.py`.
- Continued `R2` cleaning refactor: added focused unit tests for extracted scan/clean helpers in `tests/unit/test_routes_cleaning.py` (`_extract_archive_to_tmp`, `_collect_scan_files`, `_build_scan_groups_payload`, and clean-path helper coverage).
- Continued `R2` training refactor: added focused unit tests for training helper pipeline in `tests/unit/test_models_training.py` (state init/finalize roundtrip, early cancellation in `_run_yolo_training`, and successful train/finalize state updates).
- Continued `R2` training refactor: extracted shared post-train model finalize/reload flow into `_finalize_trained_model(...)` in `maic/training.py` and added focused unit coverage for missing/successful best-weights paths in `tests/unit/test_models_training.py`.
- Fixed convert metadata fallback: when `title`/`author` are not explicitly set, backend now resolves them per source from nearby `ComicInfo.xml` (`Title`, `Writer`/`Author`) before building KCC argv (`maic/routes_convert.py`).
- Fixed convert ComicInfo author parsing in `maic/routes_convert.py`: namespace-safe field lookup + multi-value split (`comma`/`semicolon`) with stable `Writer/Author/...` order and `Translator` appended last, preserving comma-separated output.
- Updated roadmap docs with post-roadmap `R1-R4` status and regenerated `docs/roadmap-ru.html`.
- Started M1 decomposition: extracted core routes from `maic/app.py` into `maic/routes_core.py`.
- Added docstrings/comments for extracted core route handlers.
- Continued M1 decomposition: extracted cleaning/browse/scan routes into `maic/routes_cleaning.py`.
- Continued M1 decomposition: extracted batch/train routes into `maic/routes_batch_train.py`.
- Continued M1 decomposition: extracted metadata routes into `maic/routes_metadata.py`.
- Started M2 validation hardening: shared parsing helpers in `maic/validation.py`.
- Applied safe numeric/json parsing in `maic/routes_core.py`, `maic/routes_batch_train.py`, and `maic/routes_cleaning.py`.
- Added shared API error helpers in `maic/api_errors.py` and applied them to core/batch/train failure paths.
- Extended `api_errors` usage to `maic/routes_cleaning.py` and `maic/routes_metadata.py`.
- Switched route modules to use shared constants from `error_codes.py` instead of literal code strings.
- Added reusable DTO-style validation helpers in `validation.py` (`require_path_exists`, `require_non_empty_str`).
- Standardized API error messages to English across core/cleaning/batch/model loading flows and updated integration expectations.
- Standardized convert API error and status messages to English across the convert integration layer.
- Standardized backend runtime logs to English in `maic/batch.py` and `maic/main.py`.
- Translated backend comments/docstrings to English in `maic/app.py`, `maic/config.py`, `maic/models.py`, and convert modules (UI translation files/strings unchanged).
- Expanded M2 DTO validation for complex payloads in batch/metadata routes and added shared list/object validators in `maic/validation.py`.
- Added integration tests for malformed complex payload handling (`INVALID_PAYLOAD`) on batch and metadata endpoints.
- Extended strict payload validation to convert routes (`/api/convert/start`, `/api/convert/scan-source`, `/api/convert/crop-preview`) with integration coverage.
- Added nested schema validation and numeric range checks for convert start payload (`per_source_crop`, `excluded_files`, `bookmarks`, and core numeric options).
- Added integration tests for malformed nested convert payloads and invalid convert option ranges.
- Extracted convert payload schema rules into `maic/convert_validation.py` and wired convert routes to use it.
- Added unit tests for convert payload validators in `tests/unit/test_convert_validation.py`.
- Normalized integration test path fixtures to platform-agnostic placeholders (removed unnecessary drive-letter literals).
- Extracted non-convert payload validation rules into `maic/payload_validation.py` and wired batch/metadata routes to use it.
- Added unit tests for batch/metadata payload validators in `tests/unit/test_payload_validation.py`.
- Unified validator message style to consistent `field must be ...` format across DTO validation modules.
- Extended non-convert DTO validation to core/cleaning payloads and wired routes to use centralized validators.
- Added unit/integration coverage for new core/cleaning payload guards (`detect-path`, `file-mtimes`, `browse-source`, `scan-folder`).
- Added typed DTO declarations in `maic/dto.py` and adopted typed payload casts in routes after successful validation.
- Resolved mypy issues at DTO/validator boundaries; `mypy maic` now passes cleanly.
- Finalized M2 error-status normalization: `fail()` default status is now `400` in `maic/api_errors.py`.
- Replaced remaining route-level `legacy_error()` usage with `fail()` in core/cleaning handlers.
- Standardized `/api/convert/serve-thumb` error responses to structured JSON (`ok/error/error_obj`) with explicit status codes.
- Updated integration tests to assert `400` for validation/error paths under the unified error contract.
- Added centralized path access guards in `maic/path_access.py` for trusted-root checks and archive member traversal validation.
- Added integration tests for security guards on `/api/lang/<lang>`, `/api/serve-image`, and `/api/convert/serve-thumb`.
- Added unit tests for archive internal path validation rules in `tests/unit/test_path_access.py`.
- Hardened `/api/lang/<lang>` with canonical path containment checks against `locale/`.
- Hardened file-serving endpoints (`/api/serve-image`, `/api/convert/serve-thumb`) with trusted-root access control and structured `INVALID_PATH` errors.
- Registered trusted read roots during source scans (`/api/scan-folder`, `/api/convert/scan-source`) to preserve valid UI preview flows.
- Removed dead `legacy_error()` helper from `maic/api_errors.py`.
- Hardened metadata routes against path traversal:
  - preset name validation + canonical path containment for `/api/presets/save|load|delete`
  - trusted-root restriction for `/api/crop-sidecar/load`.
- Added integration tests for metadata security guards (preset traversal and sidecar read-scope).
- Updated roadmap status docs (`docs/roadmap.md`, `docs/roadmap-ru.md`) to mark M2 as completed and sync remaining M2.5 items.
- Documented roadmap RU HTML generation command in `README.md`.
- Added explicit `M1` section in `docs/roadmap-ru.md` and regenerated `docs/roadmap-ru.html`.
- Hardened `/api/clean-path` output destination handling with canonical path + allowed-write-root enforcement.
- Added integration coverage for blocked unsafe `output_dir` in `/api/clean-path`.
- Removed process-wide `os.chdir()` usage from `maic/training.py` and KCC conversion flow.
- Started M3 thread-safety slice:
  - added `state_lock` in `maic/config.py` and `batch_lock` in `maic/batch.py`
  - protected batch/convert check-then-set start/stop guards with locks
  - synchronized key batch state mutations in route handlers and worker loops.
- Added integration tests for batch "already running" guard behavior.
- Added lock-protected snapshot responses for training and convert status endpoints.
- Added lock-protected convert log writes/toggle updates to reduce state read/write races.
- Optimized frontend convert status polling: adaptive `setTimeout` loop, hidden-tab slowdown, and in-flight guard to prevent overlapping `/api/convert/status` requests.
- Extended lock coverage for training/convert worker updates (progress, phase, done counters, model assignment, and output file list updates).
- Started KCC decomposition by extracting `/api/convert/scan-source` logic into `maic/kcc_scan.py`.
- Continued KCC decomposition by extracting `/api/convert/crop-preview` and `/api/convert/serve-thumb` implementations into `maic/kcc_scan.py`.
- Added integration coverage for `/api/convert/serve-thumb` missing-path validation contract.
- Continued KCC decomposition by extracting KCC environment bootstrap into `maic/kcc_env.py` and argv builder into `maic/kcc_argv.py`.
- Continued KCC decomposition by extracting nocrop/custom-crop/excluded monkey-patch logic into `maic/kcc_patch.py`.
- Continued KCC decomposition by moving `getWorkFolder` archive-folder patching into `maic/kcc_patch.py`.
- Continued KCC decomposition by extracting `/api/convert/*` route registration into `maic/routes_convert.py`.
- Continued KCC decomposition by extracting runtime helpers (convert log filtering, sidecar adapter, source relpath scan) into `maic/kcc_runtime.py`.
- Cleaned compatibility layer: `maic/app.py` now wires convert routes directly via `routes_convert` + `kcc_patch` + `kcc_runtime`, and removed temporary local compatibility wrappers.
- Removed `maic/kcc_integration.py` after stabilizing direct convert route wiring and helper injection paths.
- Added race-focused integration tests for concurrent start guards on `/api/batch/detect`, `/api/batch/clean`, and `/api/convert/start`.
- Added race-focused integration tests for concurrent state mutation/read paths on `/api/convert/log-mode` + `/api/convert/status` and `/api/batch/remove-detection` + `/api/batch/status`.
- Added race-focused integration tests for convert cancellation paths: active `/api/convert/start` followed by `/api/convert/stop`, and concurrent `/api/convert/stop` + `/api/convert/status`.
- Added race-focused integration tests for status stability under concurrent progress updates on `/api/convert/status` and `/api/batch/status`.
- Added mixed race-focused integration tests combining worker-like progress updates with concurrent control requests (`stop`, `log-mode`, `remove-detection`) and status reads.
- Added race-focused integration tests for training paths: concurrent `/api/train/start`, concurrent `/api/train/stop` + `/api/train/status`, and training status stability during concurrent training progress updates.
- Added race-focused integration tests for fine-tune paths: concurrent `/api/train/finetune` start guard behavior and concurrent `/api/train/finetune` + `/api/train/status`.
- Hardened remaining batch shared-state reads in `maic/batch.py`:
  - YOLO model is now captured under `state_lock` before worker launch (with safe fallback for mocked load paths).
  - Final detection totals are computed from a lock-protected snapshot of `batch_state["detections"]`.
- Added cooperative stop handling in `maic/training.py` worker paths:
  - training/fine-tune preprocessing loops now honor stop flag checks.
  - epoch callbacks set trainer stop flag when `/api/train/stop` is requested.
- Added integration test `test_train_finetune_stop_interrupts_worker_loop` for fine-tune worker stop/cancellation behavior.
- Polished path/import guards:
  - `maic/models.py:_ensure_imports()` is now lock-protected for deterministic lazy import initialization.
  - `maic/routes_cleaning.py:/api/scan-folder` now validates `path` before `add_allowed_root(...)` registration.
  - Removed redundant post-validation `os.path.exists(...)` checks in `maic/routes_metadata.py` ComicInfo read/write handlers.
- Hardened model loader shared-state writes:
  - `maic/models.py:load_yolo()` now reads/writes model-related `state` fields under `state_lock`.
  - `maic/models.py:load_lama()` now uses lock-protected double-check assignment for `state["lama_model"]`.
- Hardened KCC patch guard:
  - `maic/kcc_patch.py:apply_getworkfolder_patch()` now serializes `_MAIC_PATCHED_GETWORKFOLDER` check/set through a dedicated lock.
- Improved `maic/training.py` readability:
  - reformatted to standard multi-line style and replaced dense one-letter local names with clearer equivalents in training/fine-tune flows.
- Expanded roadmap with new reliability/product milestone `M3.5`:
  - temp lifecycle and `_ARCH_MAP` cleanup strategy,
  - cooperative stop for batch/convert workers,
  - shared `7z` subprocess helper,
  - backend versioning in health contract,
- Continued M3.5 runtime reliability implementation:
  - added backend version source in `maic/version.py`, exposed it in `/api/health`, and logged version at startup (`maic/main.py`).
  - added shared 7z runtime helper `maic/sevenzip.py` (`find_7z` + `run_7z`) and migrated repeated call sites from `maic/routes_cleaning.py` and `maic/kcc_scan.py`.
  - added integration coverage for health version field (`tests/integration/test_health.py`) and unit coverage for 7z helper behavior (`tests/unit/test_sevenzip.py`).
  - added and validated M3.5 batch controls and resource hygiene:
    - `/api/batch/stop` contract tests (`tests/integration/test_batch_train_routes.py`),
    - user-mask eviction unit tests (`tests/unit/test_batch_state.py`),
    - app-level temp extraction registration/pruning/cleanup lifecycle wiring (`maic/app.py`).
- Completed M3.5 runtime baseline:
  - added persistent settings module `maic/settings.py` with atomic JSON writes and OS-specific user config path.
  - wired settings persistence for device/model/path/port/output defaults via `maic/config.py`, `maic/main.py`, `maic/routes_core.py`, `maic/routes_convert.py`, and `maic/routes_cleaning.py`.
  - added graceful shutdown handling in `maic/main.py` (SIGINT/SIGTERM, cooperative batch stop, convert/training stop flags, runtime temp cleanup).
  - aligned Windows launcher with Linux launcher isolation by adding venv create/activate flow to `start.bat`.
  - made LaMa fallback explicit in logs (`maic/models.py`, `maic/batch.py`) when inpaint fallback is used.
  - added unit tests for settings and 7z helper behavior (`tests/unit/test_settings.py`, `tests/unit/test_sevenzip.py`).
- Started M4 coverage expansion:
  - added unit tests for `models.py` and `training.py` guard/fallback paths (`tests/unit/test_models_training.py`).
  - introduced app factory `create_app()` in `maic/app.py` and added integration coverage (`tests/integration/test_app_factory.py`).
- Completed M4/M5 roadmap tasks:
  - added KCC patch lifecycle unit coverage (`tests/unit/test_kcc_patch.py`).
  - defined coverage baseline target in `pyproject.toml` (`tool.coverage` fail-under/report settings).
  - split monolithic frontend into static assets (`maic/static/index.html`, `maic/static/frontend.css`, `maic/static/frontend.js`) and switched Flask root route to static serving.
  - removed external Google Fonts dependency from frontend CSS for offline-safe behavior.
  - added integration checks for static frontend serving/offline CSS (`tests/integration/test_frontend_static.py`).
- Added post-roadmap execution plan document `NEXT_STEPS.md` with prioritized follow-up work.
- Encoding and text hygiene pass:
  - cleaned mojibake/corrupted launcher text in `run.py` and `start.sh`.
  - refreshed `docs/roadmap-ru.md` and regenerated `docs/roadmap-ru.html` with valid UTF-8 output.
- Added continuation roadmap after `M1-M5`: `docs/roadmap-next.md` (R1-R4 stages based on `NEXT_STEPS.md` + accepted `REFACTORING.md` proposals).
- Simplified `NEXT_STEPS.md` to point to the active detailed plan.
- R1 runtime/state hygiene updates:
  - moved hardware probing from import-time into explicit `probe_hardware()` runtime call path.
  - introduced typed state declarations (`maic/state_types.py`) and typed global state annotations.
  - unified image extension constants via `config.IMAGE_EXTS` across app/path access.
  - switched `/api/health` to lock-based state snapshot reads.
  - moved atexit cleanup registration to explicit runtime bootstrap hook (`register_atexit_cleanup`).
- R2 refactor start:
  - added shared contour-to-YOLO-label helper in `maic/training.py`.
  - renamed ambiguous training callbacks/thread function names for readability.
  - moved `time` import in convert route to module scope.
  - extracted nested convert `_LiveWriter` into module-level helper in `maic/routes_convert.py`.
  - graceful shutdown behavior,
  - persisted runtime config file.
- Expanded `M3.5`/`M4`/`M5` roadmap scope with additional architecture/product hardening:
  - remove `batch.py` -> `app.py` cyclic coupling via explicit dependency wiring,
  - align `start.bat` with venv-based launcher flow,
  - make LaMa -> inpaint fallback explicitly visible in logs/status,
  - add `create_app()` app-factory task for test isolation,
  - remove hard dependency on external CDN fonts for offline UI behavior.
- Fixed RU roadmap localization consistency:
  - translated remaining English fragments in `docs/roadmap-ru.md` (`M1`, `Status/Result`, `Scope` -> `�����`),
  - regenerated `docs/roadmap-ru.html`.










