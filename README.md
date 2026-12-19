# SnapText

**Screen to Text. Instantly.**

SnapText is a lightweight Windows 10/11 desktop utility: press a global hotkey, select a screen
region, and the recognized text is copied to the clipboard automatically. All OCR runs locally.

## Project documents

- [`idea.md`](idea.md) — product concept, requirements, and MVP scope
- [`concept.md`](concept.md) — Phase 0 proof-of-concept script
- [`implementation.md`](implementation.md) — decisions, architecture, and the task plan

## Status

Pre-development. Phase 1 establishes the project foundation: configuration, paths, logging,
preprocessing, layout reconstruction, OCR engine abstraction, clipboard service, and app
bootstrap. Feature phases (tray, hotkey, overlay, history, settings, packaging) follow the task
list in `implementation.md`.

## Repository layout

```
src/snaptext/         Application package
  app.py              QApplication bootstrap (single instance + tray placeholder)
  config.py           Versioned JSON settings
  paths.py            %APPDATA% / %LOCALAPPDATA% locations (XDG fallback)
  logging_setup.py    Rotating file logging
  core/               UI-independent processing
    preprocess.py     raw / basic / threshold image variants
    layout.py         Text cleanup and monospace indentation reconstruction
    clipboard.py      Qt clipboard + Win32 private clipboard
    ocr/              OcrEngine interface, Windows OCR, Tesseract
  services/           Pipeline, hotkey, history, settings (later phases)
  ui/                 PySide6 windows and tray
tests/unit/           Fast cross-platform unit tests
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
