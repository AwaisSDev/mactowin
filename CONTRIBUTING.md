# Contributing to mactowin

Thanks for helping! mactowin is MIT licensed, and contributions are accepted under the same
licence.

## Setup

```bash
pip install -e ".[dev]" pefile
pytest                  # unit tests, no network
pytest --e2e            # end-to-end: downloads runtimes and runs the converted .exe files
```

The end-to-end tests run converted programs natively on Windows. On Linux they need Wine
(`wine64`) and, for GUI runtimes, `xvfb-run`. Some environments break Wine through their
variables, so the test helper starts Wine with a clean environment.

## Project layout

```text
mactowin/
  cli.py, gui.py          command line and Tk front-end
  core.py                 analyse -> convert -> package pipeline, report, Inno Setup script
  inputs.py               .app/.zip/.tar/.dmg/.pkg extraction (xar, cpio, pbzx readers)
  bundle.py, macho.py     .app bundle model and Mach-O reader
  pe.py                   pure-Python PE resource editor (icons, version info, RCDATA)
  icons.py                icns -> ico (pure Python PNG codec, optional Pillow)
  asar.py                 Electron ASAR reader/writer
  npm.py                  npm registry + Windows replacements for native Node addons
  pyinstaller.py          PyInstaller CArchive/PYZ readers
  download.py             cached, verified downloads; RemoteZip (HTTP range extraction)
  launcher/               C source + prebuilt launcher stubs (build: make -C mactowin/launcher)
  converters/             one module per framework
tests/
  fixtures.py             builders for synthetic Mac bundles, PyInstaller archives, DMGs
```

## Adding a framework

1. Create `mactowin/converters/<name>.py` with a `Converter` subclass.
   - `detect(bundle)` returns a `Detection` or `None`. Keep it cheap: check files and plists
     first, and pass `max_bytes` to `scan_strings` when scanning binaries.
   - Set `support` to `FULL`, `PARTIAL` or `NONE`, and explain caveats in `notes`.
   - `convert(bundle, det, ctx)` writes the Windows app into `ctx.out_dir` and returns a
     `ConvertResult`. Use `download()` (with a checksum when one is published),
     `pe.edit_executable()` for branding and `make_launcher()` when the runtime needs a
     command line.
2. Register it in `mactowin/converters/__init__.py`. Order matters: specific detectors go first.
3. Add a fixture builder to `tests/fixtures.py`, detection tests to `tests/test_detection.py`
   and an end-to-end test to `tests/test_e2e.py` that **runs** the converted app and checks its
   output.
4. Add it to the tables in `README.md` and `mactowin/cli.py` (`FRAMEWORK_TABLE`).

## Guidelines

- No required third-party dependencies in the package (optional ones are fine behind
  `try/except ImportError`).
- Never execute code from the app being converted while analysing it.
- Prefer official runtime sources and verify downloads.
- Be honest in reports. If something won't work on Windows, say so in a warning.
