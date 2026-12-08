# Native MAiC CLI

This adds a CLI to run.py while preserving the existing UI entry point. The
CLI calls the native MAiC converters directly. No browser, HTTP listener,
KCC, Kindle Previewer or kindlegen is needed.

## Windows quick start

From the MAiC project directory:

    & '.\venv\Scripts\python.exe' run.py convert --help
    & '.\venv\Scripts\python.exe' run.py profiles
    & '.\venv\Scripts\python.exe' run.py convert 'C:\manga\Volume-24' --config .\kindlemanga-native.json --dry-run

Remove --dry-run to build when you are ready. Use a CUDA-enabled Python for
--device cuda. By default each finished book goes beside its source folder, not inside it.
When rebuilding, existing files for the selected formats are backed up in a
separate .maic-backup-* folder next to the book and replaced only after all
selected formats have built successfully. Original scans and metadata are
not overwritten. Multiple volumes can be passed in one command.

Use -o or --output to choose a separate destination for experiments;
existing files in that destination are protected unless you add --replace.

Formats: epub, mobi, kfx, kfx+mobi (default). Native inputs are folders of
images; the native engine also recognizes nested ZIP/CBZ chapters. A standalone
archive should be extracted first, with the Sidecar and Chapter names next to
the resulting volume folder. No KCC fallback is attempted.

## Settings and metadata

All exposed settings appear under convert --help. Use --config with native
JSON keys (see kindlemanga-native.json); explicit flags override the file.
Native settings include direction, device profile/custom size, color, PNG or
JPEG/quality, padding and background, fixed spread and rotation logic,
native crop/page-number/watermark cleanup, MangaJPEG, Manga Ora, and preview
correction. The CLI rejects KCC-only settings rather than silently ignoring
them. HQ and mozJPEG are unavailable in native KFX modes.

Sidecar and chapter_names.json are discovered next to each volume; override
with --sidecar and --chapter-names for one volume. Manual sidecar bookmarks
win; titles from Chapter names fill unbookmarked chapter folders. Page
exclusions and corrections are passed to the shared native engine. The CLI
stages copies and never writes back to the source metadata.

--device auto uses CUDA for the neural passes if available in that Python.
--device cpu skips CUDA. --device cuda errors if CUDA is unavailable; it never
silently substitutes CPU. Cropping, page loading, and format serialization
need not load the GPU. This CLI is for native conversion, not GUI, OCR training,
or editing source scans interactively.
