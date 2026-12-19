# SnapText

**Screen to Text. Instantly.**

SnapText is a lightweight Windows 10/11 desktop utility: press a global hotkey, select a screen
region, and the recognized text is copied to the clipboard automatically. All OCR runs locally.

## Project documents

- [`idea.md`](idea.md) — product concept, requirements, and MVP scope
- [`concept.md`](concept.md) — Phase 0 proof-of-concept script
- [`implementation.md`](implementation.md) — decisions, architecture, and the task plan

## Status

Phases 1–2 complete: project foundation (configuration, paths, logging, preprocessing, layout
reconstruction, OCR engines, clipboard) plus the tray icon and menu, global hotkey with
conflict recovery, launch-at-startup toggle, and close/minimize-to-tray hooks. Remaining phases
(capture overlay, OCR pipeline, main window, history, settings dialog, packaging) follow the
task list in `implementation.md`.

## Repository layout

```
src/snaptext/         Application package
  app.py              QApplication bootstrap + controller wiring tray, hotkey, settings, startup
  config.py           Versioned JSON settings
  paths.py            %APPDATA% / %LOCALAPPDATA% locations (XDG fallback)
  logging_setup.py    Rotating file logging
  single_instance.py  QLocalServer single-instance guard
  core/               UI-independent processing
    preprocess.py     raw / basic / threshold image variants
    layout.py         Text cleanup and monospace indentation reconstruction
    clipboard.py      Qt clipboard + Win32 private clipboard
    ocr/              OcrEngine interface, Windows OCR, Tesseract
  services/           Runtime services
    hotkey.py         RegisterHotKey + native event filter (no polling)
    hotkey_spec.py    Hotkey parsing/formatting and conflict-prompt loop
    settings.py       Live settings load/persist/change notifications
    startup.py        Per-user HKCU Run key with verification
    pipeline.py       Capture → OCR → clipboard (Phase 4)
    history.py        SQLite history (Phase 6)
  ui/                 PySide6 windows and tray
    tray.py           Tray icon/menu + close/minimize-to-tray behavior
tests/unit/           Fast cross-platform unit tests (+ Windows-only Qt/hotkey tests)
tests/integration/    Real OCR engine tests (Windows)
```

## Development environment

This repository is set up for **WSL2 (Ubuntu) + a Windows host**:

- The working tree lives on the Windows drive at `C:\Users\User\Developer\Projects\SnapText`
  (`/mnt/c/Users/User/Developer/Projects/SnapText` from WSL).
- Windows-native Python 3.12 lives in `.venv-win/` — used for PySide6, WinRT OCR, mss, clipboard,
  and later PyInstaller.
- A Linux venv at `~/.venvs/snaptext-linux` runs the cross-platform core tests.

### Run tests

```bash
# Linux side (core only)
~/.venvs/snaptext-linux/bin/python -m pytest

# Windows side (core + Windows-only tests)
./.venv-win/Scripts/python.exe -m pytest
```

See `implementation.md` §19 for full environment details, including the Tesseract binary path.

## License

MIT — see [`LICENSE`](LICENSE).
