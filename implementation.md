# SnapText — Implementation Plan

**Status:** Pre-development — **defaults locked (§2.1)**
**Inputs:** `idea.md` (product concept), `concept.md` (Phase 0 proof of concept)
**Scope of this document:** decisions, target architecture, and an ordered task list from validation gate to v1.0.

---

## 1. How this plan relates to the other documents

| Document | Role |
|---|---|
| `idea.md` | Product requirements and MVP scope — the source of truth for *what* ships |
| `concept.md` | Throwaway Phase 0 spike — proves the hot path is fast/accurate enough, and seeds the core modules |
| `implementation.md` | This file — *how* and *in what order* the product gets built |

The PoC is treated as **Phase 0** (validation gate). It is not product code, but `preprocess`, `layout`, the engine abstraction, and the clipboard logic are ported forward with tests.

---

## 2. Decisions

These are the open points where `idea.md` and the PoC disagree or where the spec is silent. **All decisions are locked as of planning**; each has a rationale and a trigger to revisit.

### 2.1 Locked defaults

| Item | Locked value | Revisit trigger |
|---|---|---|
| Default OCR engine | **Windows.Media.Ocr default; Tesseract optional "Code mode"** | Bench shows Tesseract >3 accuracy points on the UI corpus, or code/terminal extraction is a primary use case |
| History storage | **Text only by default; thumbnails opt-in; retention 100 entries / 30 days** | Users explicitly ask for visual history |
| Default hotkey | **Ctrl+Alt+T**; recorder in settings; conflict detection | Real users report collisions |
| Test setup | **Windows 11 + `windows-latest` CI**; scaling 100/125/150/200% on one monitor; genuine mixed-DPI hardware testing deferred | Only Windows 10 matters to users |
| Benchmark corpus | **Synthetic/public samples first; 30–50 real captures required before any accuracy claim** | Real captures are already available |

### 2.2 Decision log

| ID | Decision | Locked choice | Rationale | Revisit when |
|---|---|---|---|---|
| D1 | Default OCR engine | **Windows.Media.Ocr default; Tesseract optional "Code mode"** | Zero install, offline, fast, no bundled language data; the PoC already abstracts both engines | Bench shows Tesseract >3 accuracy points on the UI corpus, or code/terminal extraction is a primary use case |
| D2 | Engine abstraction | Keep `OcrEngine` (image → text) as the seam | Enables A/B, per-mode engines, and graceful fallback | — |
| D3 | UI framework | **PySide6** as specified | Matches `idea.md`; native-feeling tray + windows | — |
| D4 | Global hotkey | `RegisterHotKey` + `QAbstractNativeEventFilter`; **no polling loop**; default hotkey **Ctrl+Alt+T** | Removes the PoC's 10 ms poll, lowers idle CPU, lower latency; tested in the PoC | Real users report collisions |
| D5 | Clipboard | **Qt clipboard for normal copies + Win32 formats for private mode** | Qt does not expose the "exclude from history / cloud sync" formats | A Qt API appears that covers them |
| D6 | Threading | Capture + overlay on the GUI thread; **preprocess + OCR on a `QThreadPool` worker** | Keeps the overlay and tray responsive | — |
| D7 | Persistence | **SQLite (WAL) for history; JSON for settings; text-only default; thumbnails opt-in; retention 100 entries / 30 days** | Matches spec, keeps the privacy story simple | Users ask for image history |
| D8 | Multi-monitor overlay | **One frameless overlay window per screen**, capture from the virtual desktop | A single window spanning mixed-DPI monitors mis-scales in Qt | — |
| D9 | Packaging | **PyInstaller `onedir` + Inno Setup (per-user); portable `onedir` zip; `onefile` optional** | Faster cold start, fewer AV false positives than onefile | Distribution feedback |
| D10 | Startup | Per-user `HKCU\...\Run` key, toggle in settings | No admin prompt | — |
| D11 | Auto-update | **None in MVP** | Out of scope; keeps the build simple | Post-1.0 |
| D12 | Telemetry | **None**; optional local-only performance log | Privacy is a core principle | — |
| D13 | Test environment | **Windows 11 + `windows-latest` CI**; core developed and unit-tested cross-platform; scaling 100/125/150/200% on one monitor; mixed-DPI hardware testing deferred | Agent environment is Linux; CI supplies the Windows runner; single-monitor scaling catches most DPI bugs | Mixed-DPI hardware becomes available |
| D14 | Benchmark corpus | **Synthetic/public samples first; 30–50 real captures before any accuracy claim** | Synthetic unblocks the pipeline; only real captures prove the claim | Real captures are already available |

### Engine decision gate (D1)

Windows OCR is the locked default. Run the Phase 0 bench to confirm it (or flip it), using these criteria:

- Mean character accuracy ≥ 95% on the UI-text corpus (light and dark).
- Median release → clipboard ≤ 800 ms; p95 ≤ 1000 ms.
- No install prompts, no network access.
- Code/terminal samples: Tesseract with `keep_layout` may win; if so, offer it as a **"Code mode"** engine rather than the default.

If Windows OCR meets the bar, ship it by default and keep Tesseract optional. If not, bundle Tesseract (`eng` only) and accept the installer size.

---

## 3. Target architecture

### 3.1 Repository layout

```
snaptext/
├── pyproject.toml
├── README.md
├── LICENSE
├── idea.md
├── concept.md
├── implementation.md
├── src/snaptext/
│   ├── __main__.py
│   ├── app.py                  # QApplication bootstrap, single instance, shutdown
│   ├── config.py               # JSON settings, defaults, versioned schema
│   ├── paths.py                # %APPDATA% / %LOCALAPPDATA% locations
│   ├── logging_setup.py
│   ├── core/
│   │   ├── capture.py          # mss virtual-desktop grab
│   │   ├── preprocess.py       # variants, upscale, auto-invert, Otsu
│   │   ├── layout.py           # indentation/word-gap reconstruction
│   │   ├── clipboard.py        # Qt + Win32 private flags
│   │   └── ocr/
│   │       ├── base.py         # OcrEngine interface
│   │       ├── windows.py      # Windows.Media.Ocr
│   │       └── tesseract.py    # pytesseract (optional)
│   ├── services/
│   │   ├── pipeline.py         # capture → crop → preprocess → OCR → clipboard
│   │   ├── hotkey.py           # RegisterHotKey + native event filter
│   │   ├── history.py          # SQLite repository
│   │   ├── settings.py         # load/save/apply
│   │   └── startup.py          # HKCU Run key
│   ├── ui/
│   │   ├── tray.py
│   │   ├── overlay.py          # per-screen selection windows
│   │   ├── main_window.py
│   │   ├── result_view.py
│   │   ├── history_view.py
│   │   ├── settings_dialog.py
│   │   ├── hotkey_edit.py
│   │   └── theme.py
│   └── resources/              # icons, stylesheets, version info
├── tests/
│   ├── unit/
│   ├── ui/
│   └── fixtures/bench/         # corpus + ground-truth .txt
└── packaging/
    ├── snaptext.spec
    ├── installer.iss
    └── build.ps1
```

### 3.2 Runtime flow

```
RegisterHotKey (native)
        │ WM_HOTKEY
        ▼
CaptureService.grab_virtual_screen()          # frozen frame, all monitors
        ▼
Overlay windows (one per screen, dimmed)      # user drags a rectangle
        ▼
crop = frame.crop(box)                        # GUI thread, ~ms
        ▼
worker thread: preprocess → OcrEngine → text  # QThreadPool
        ▼
ClipboardService.copy(text, private=…)        # Qt or Win32
        ▼
Notification (tray balloon / toast) + history insert
```

### 3.3 Performance budgets

| Stage | Target |
|---|---|
| Hotkey → overlay visible | ≤ 150 ms |
| Mouse release → clipboard (p50) | ≤ 700 ms |
| Mouse release → clipboard (p95) | ≤ 1000 ms |
| Cold start → tray ready | ≤ 3 s |
| Idle CPU | ~0% |
| Resident memory | < 150 MB |

Instrument the pipeline the same way the PoC does; write a local-only perf log when enabled.

---

## 4. Phase 0 — Validation gate

*Goal: convert the PoC into a decision, then stop touching throwaway code.*

- [ ] **P0-01** Build the corpus: start with synthetic/public samples; collect 30–50 real captures per `concept.md` (light/dark UI, small fonts, code, terminals, dialogs, video frames, scans, second monitor at a different DPI). Correct each `.txt` by hand.
  - *Done when:* every image has a reviewed ground-truth `.txt`. **No accuracy claim is made until the 30–50 real captures exist.**
- [ ] **P0-02** Run `python snaptext_poc.py --bench shots` with both engines and all variants.
  - *Done when:* `results.csv` exists and per-image outputs are reviewed for obvious OCR failures.
- [ ] **P0-03** Confirm or flip the locked defaults in §2.1 against the Engine decision gate (D1); record the preprocessing variant default, `keep_layout` default, and upscale heuristics.
  - *Done when:* D1 is confirmed or flipped against the D1 criteria and recorded here.
- [ ] **P0-04** Freeze the PoC: commit it as reference, tag `poc-0.1`, add a note that it is not product code.
  - *Done when:* the repo has a tag and the PoC is excluded from packaging/tests.

**Gate:** P0-03 signs off the engine choice. Because the §2.1 defaults are already locked, **Phase 1 cross-platform core work may proceed in parallel**; flipping the default engine is a configuration/engine choice, not a rewrite.

---

## 5. Phase 1 — Project foundation

- [x] **P1-01** `git init`, `.gitignore`, `LICENSE`, `README.md`.
- [x] **P1-02** `pyproject.toml`: deps (`PySide6`, `mss`, `Pillow`, `pytesseract` optional, `winrt-*`), dev deps (`pytest`, `pytest-qt`, `ruff`), Python ≥ 3.10.
- [x] **P1-03** Create the `src/snaptext` package skeleton from §3.1.
- [x] **P1-04** Port `preprocess` (variants, scale, auto-invert, Otsu) with unit tests on golden images.
- [x] **P1-05** Port `layout_lines` with unit tests on synthetic word boxes.
- [x] **P1-06** Port the OCR engines behind `core/ocr/base.py`, plus an engine factory with availability detection.
- [x] **P1-07** Port the clipboard logic into `ClipboardService` (Qt path + Win32 private path).
- [x] **P1-08** Implement `config.py` + `paths.py` (versioned JSON in `%APPDATA%\SnapText`).
- [x] **P1-09** Implement logging (rotating file in `%LOCALAPPDATA%\SnapText\logs`).
- [x] **P1-10** Single-instance guard (`QLocalServer` or named mutex) that surfaces the existing window.
- [x] **P1-11** App bootstrap: `QApplication`, tray placeholder, clean quit.
- [x] **P1-12** CI on `windows-latest`: lint + unit tests.

*Done when:* the package imports, tests pass in CI, and the app starts to a tray placeholder.

---

## 6. Phase 2 — Tray and global hotkey

- [x] **P2-01** Tray icon + menu (Capture, Open, Settings, Quit) with correct enable/disable states.
- [x] **P2-02** `HotkeyService` using `RegisterHotKey` and a `QAbstractNativeEventFilter` for `WM_HOTKEY` (no polling).
- [x] **P2-03** Conflict handling: detect `ERROR_HOTKEY_ALREADY_REGISTERED` and prompt for another combo.
- [x] **P2-04** Register/unregister on settings change and on shutdown.
- [x] **P2-05** Startup toggle via `HKCU\...\Run` with verification on next launch.
- [x] **P2-06** Close-to-tray behavior and "minimize to tray" setting hook.

*Done when:* the hotkey fires reliably from any app and survives a settings change without restart.

---

## 7. Phase 3 — Capture and selection overlay

- [x] **P3-01** `CaptureService`: grab the virtual desktop once per invocation; return image + origin.
- [x] **P3-02** One frameless, topmost overlay per `QScreen`, covering that screen's geometry.
- [x] **P3-03** Dim the frozen frame, crosshair cursor, live selection rectangle, `W × H` label.
- [x] **P3-04** Cancel on Escape / right-click; ignore selections under the minimum size.
- [x] **P3-05** Map selection coordinates to physical pixels correctly across mixed DPI and negative origins.
- [x] **P3-06** Constrain a drag to the screen it started on; show all overlays simultaneously.
- [x] **P3-07** Instrument and record hotkey → overlay latency.
- [ ] **P3-08** Manual test: 100/125/150/200% scaling, monitors left of and above primary.
  - Automated tests cover 100–200% mapping and negative virtual origins; a physical
    mixed-DPI multi-monitor pass is still required before checking this off.

*Done when:* selection is pixel-accurate on a mixed-DPI multi-monitor setup and the overlay appears within budget.

---

## 8. Phase 4 — OCR pipeline and clipboard

- [x] **P4-01** `pipeline.py`: orchestrate capture → crop → preprocess → OCR → clipboard.
- [x] **P4-02** Run preprocess + OCR on a `QThreadPool` worker; keep the UI responsive; show a busy state.
- [x] **P4-03** Handle empty results: distinct feedback, clipboard untouched.
- [x] **P4-04** Success/failure notification (tray balloon or lightweight toast) per settings.
- [x] **P4-05** Wire the private-clipboard option into `ClipboardService`.
- [x] **P4-06** End-to-end timing instrumentation and optional perf log.
- [x] **P4-07** Graceful handling of missing engine / missing language pack, with a clear message.

*Done when:* a full hotkey-to-clipboard run works end to end within the performance budget, with no UI freeze.
- Verified on the Windows host: synthetic selection release → clipboard 162–271 ms warm/cold
  (budget ≤700 ms p50), full hotkey → overlay → drag → clipboard smoke 541 ms (overlay visible
  at ~297 ms), worker off the GUI thread, no UI freeze.

---

## 9. Phase 5 — Main window and result UI

- [ ] **P5-01** Main window shell with navigation (Capture, Recent, History, Settings).
- [ ] **P5-02** Recent extractions list.
- [ ] **P5-03** Result view: captured image preview, editable text, Copy, Export (`.txt` / `.md`).
- [ ] **P5-04** History view: search, copy, delete entry, clear all.
- [ ] **P5-05** Light/dark theme application and persistence.
- [ ] **P5-06** Keyboard accessibility: shortcuts, focus order, Escape to close.

*Done when:* a user can review, edit, copy, and export any past extraction.

---

## 10. Phase 6 — Persistence

- [ ] **P6-01** SQLite schema + migration mechanism.

  ```sql
  CREATE TABLE extractions (
      id          INTEGER PRIMARY KEY,
      created_at  TEXT    NOT NULL,   -- ISO-8601 UTC
      text        TEXT    NOT NULL,
      char_count  INTEGER NOT NULL,
      engine      TEXT    NOT NULL,
      duration_ms INTEGER,
      pinned      INTEGER NOT NULL DEFAULT 0,
      thumbnail   BLOB                -- NULL by default (privacy)
  );
  ```

- [ ] **P6-02** History repository: insert, list, search (FTS or `LIKE`), delete, clear, retention pruning.
- [ ] **P6-03** Retention policy from settings (count and/or age).
- [ ] **P6-04** Settings persistence with a schema version and safe defaults on corrupt files.
- [ ] **P6-05** Privacy default: store text only; thumbnails opt-in and off by default.
- [ ] **P6-06** Unit tests for the repository and retention.

*Done when:* history survives restarts, respects retention, and contains no images unless the user opted in.

---

## 11. Phase 7 — Settings

- [ ] **P7-01** Settings dialog with sections: General, Hotkey, OCR, Clipboard, Notifications, Appearance, History.
- [ ] **P7-02** Hotkey recorder widget with validation and conflict feedback.
- [ ] **P7-03** Language selector: enumerate available Windows OCR packs (and Tesseract languages if shipped).
- [ ] **P7-04** Toggles: launch at startup, private clipboard, notifications, theme, history retention.
- [ ] **P7-05** Apply changes live where possible; restart only when required, and say so.
- [ ] **P7-06** Reset-to-defaults action.

*Done when:* every setting in `idea.md:155-165` is configurable and takes effect.

---

## 12. Phase 8 — Hardening and testing

- [ ] **P8-01** Unit coverage ≥ 80% for `core/` and `services/`.
- [ ] **P8-02** `pytest-qt` smoke tests: tray menu, settings apply, result copy.
- [ ] **P8-03** Manual test matrix (see §14) executed and recorded.
- [ ] **P8-04** Error paths: OCR failure, clipboard contention, missing language, corrupt DB/config.
- [ ] **P8-05** Performance validation against §3.3 on a representative machine.
- [ ] **P8-06** Crash handling: capture traceback to the log, recover to tray, no silent exits.

*Done when:* the matrix passes and no P1/P2 defects remain open.

---

## 13. Phase 9 — Packaging and distribution

- [ ] **P9-01** PyInstaller `onedir` spec: icon, version resource, hidden imports for `winrt`.
- [ ] **P9-02** If Tesseract ships: bundle `tesseract.exe` + `eng` data; include third-party licenses (Tesseract Apache-2.0, PySide6 LGPL).
- [ ] **P9-03** Inno Setup installer: per-user, no admin, Start-menu shortcut, optional startup.
- [ ] **P9-04** Portable `onedir` zip build.
- [ ] **P9-05** Smoke test on a clean Windows VM with **no Python installed**.
- [ ] **P9-06** README/user guide and changelog.

*Done when:* both artifacts install/run on a clean machine and meet the success criteria in `idea.md:309-319`.

---

## 14. Phase 10 — Release

- [ ] **P10-01** Set version `1.0.0`, tag the release.
- [ ] **P10-02** Release notes and SHA-256 checksums.
- [ ] **P10-03** Verify success criteria 1–7 from `idea.md` one by one.
- [ ] **P10-04** Publish artifacts; open a backlog for post-1.0 (no AI/cloud/accounts per MVP scope).

---

## 15. Test matrix

| Dimension | Cases |
|---|---|
| OS | Windows 11 current (locked primary); Windows 10 22H2 if available |
| Display scaling | 100%, 125%, 150%, 200% |
| Monitors | single monitor (locked minimum); dual same DPI / mixed DPI where hardware is available |
| Source apps | browser, Office, VS Code/terminal, PDF viewer, image viewer, video player, RDP session, elevated app |
| Content | light UI, dark UI, small fonts, code (monospace), non-Latin if language installed, low contrast |
| Interaction | Escape cancel, right-click cancel, tiny selection, rapid repeated hotkeys |
| Lifecycle | startup toggle, sleep/resume, second launch, quit while processing |

---

## 16. Definition of done (per task)

A task is done when:

1. Code is merged and lint-clean.
2. Tests cover the new behavior (or a manual check is recorded for UI-only work).
3. Performance stays within §3.3 budgets.
4. User-facing strings and settings are wired, not hardcoded.
5. No new TODO without a tracked task ID.

---

## 17. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| OCR accuracy below expectation | Core value fails | Phase 0 gate; dual-engine abstraction; preprocessing variants |
| Mixed-DPI overlay misalignment | Wrong crops | Per-screen overlays; explicit coordinate mapping; matrix testing |
| PyInstaller AV/SmartScreen warnings | Install friction | `onedir`; code signing when budget allows; clean-VM testing |
| Tesseract bundle size / licensing | Large installer, compliance | Ship Windows OCR by default; bundle Tesseract only if the bench requires it |
| Windows OCR language pack missing | Empty/failed OCR | Detect packs; guide install; fall back to Tesseract |
| Clipboard contention | Copy silently fails | Retry loop from PoC; verify content after set |
| Elevated/RDP edge cases | Inconsistent behavior | Explicit matrix cases; document known limits |
| Scope creep into AI/cloud | Dilutes MVP | MVP "not included" list in `idea.md` is binding |

---

## 18. Open questions

**Resolved (locked defaults, §2.1):**

- ~~Does the MVP ship Tesseract at all?~~ → Windows OCR is the default; Tesseract is an optional "Code mode" engine, confirmed or flipped by the Phase 0 bench.
- ~~Default hotkey?~~ → `Ctrl+Alt+T`, configurable via the recorder with conflict detection.
- ~~Are thumbnails stored?~~ → History is text-only by default; thumbnails opt-in; retention 100 entries / 30 days.

**Still open (resolve before Phase 9):**

1. Installer-first or portable-first for the first release?
2. Is code signing funded before 1.0?

---

## 19. Local development environment (WSL2 + Windows host)

The working tree lives on the Windows drive so native Windows Python and PyInstaller use a real Windows path. WSL is the control room.

| Item | Value |
|---|---|
| Repo (Windows) | `C:\Users\User\Developer\Projects\SnapText` |
| Repo (WSL) | `/mnt/c/Users/User/Developer/Projects/SnapText` |
| Windows host | Build 22621 (22H2), user `User` |
| Windows Python | 3.12.10, user install (`%LOCALAPPDATA%\Programs\Python\Python312`) |
| Windows venv | `.venv-win/Scripts/python.exe` (PySide6 6.12.1, mss, Pillow, pytesseract, winrt, pytest, pytest-qt, ruff) |
| Linux venv | `~/.venvs/snaptext-linux/bin/python` (pytest, pytest-qt, ruff, Pillow) |
| Windows OCR | Available: `en-GB`, `en-US` |
| Tesseract | 5.4.0 at `C:\Program Files\Tesseract-OCR\tesseract.exe` — not on the WSL-spawned PATH, pass the path explicitly (`pytesseract.pytesseract.tesseract_cmd`) |

### Commands from WSL (repo root)

```bash
# Run Windows-native code (app, pytest-qt, bench, OCR)
./.venv-win/Scripts/python.exe -m pytest tests/unit
./.venv-win/Scripts/python.exe path/to/script.py

# Run pure-Python tests on the Linux side
~/.venvs/snaptext-linux/bin/python -m pytest tests/unit
```

- Never use WSLg to display the product UI, and never run `python3` for Win32 APIs (`RegisterHotKey`, `mss` capture, Win32 clipboard, Windows OCR). Those must go through `.venv-win`.
- Interactive checks (hotkey, overlay, tray) are run on the Windows desktop with the user at the keyboard.
- Both environments share the same `.git`; keep line endings LF (`.gitattributes` handles it). If Git reports dubious ownership, add the repo to `safe.directory`.
