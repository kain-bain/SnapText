"""
SnapText proof of concept (Phase 0)
===================================
Throwaway script that answers one question: is the core flow accurate and fast
enough to build a product on?

Flow:  global hotkey -> frozen screenshot -> selection overlay -> preprocessing
       -> OCR engine -> clipboard.  Timings for every stage are printed.

SETUP (Windows 10/11, Python 3.10+ from python.org so Tkinter is included)
    pip install mss pillow pytesseract
    pip install winrt-runtime winrt-Windows.Foundation winrt-Windows.Foundation.Collections
    pip install winrt-Windows.Globalization winrt-Windows.Graphics.Imaging
    pip install winrt-Windows.Media.Ocr winrt-Windows.Storage.Streams
    Tesseract engine only: install Tesseract 5 for Windows (e.g. the UB Mannheim
    build). Windows OCR needs an OCR language pack, which most English installs
    already have (Settings > Time & language > Language & region).
    You only need one engine to start; missing engines are skipped with a message.

USAGE
    python snaptext_poc.py                       hotkey mode (default Ctrl+Alt+T), Ctrl+C quits
    python snaptext_poc.py --once                one capture now, no hotkey
    python snaptext_poc.py --engine tesseract --variant threshold
    python snaptext_poc.py --keep-layout         rebuild code indentation (Tesseract drops it by default)
    python snaptext_poc.py --private-clipboard   keep copies out of Win+V history / cloud sync
    python snaptext_poc.py --save-dir shots      save every crop (+ OCR text) as PNG/TXT
    python snaptext_poc.py --bench shots         score every engine x variant on a folder

BUILDING THE BENCHMARK SET
    Run with --save-dir shots and capture 30-50 real examples (light/dark UI,
    small fonts, code, terminals, error dialogs, video frames, scans, a second
    monitor at a different DPI). Each capture_*.png gets a capture_*.txt holding
    the OCR output; open each .txt and correct it by hand. That corrected text is
    the ground truth that --bench scores against.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import ctypes
import io
import statistics
import struct
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps, ImageStat

IS_WINDOWS = sys.platform == "win32"
VARIANTS = ("raw", "basic", "threshold")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}

HOTKEY_ID = 0x5EA7
WM_HOTKEY = 0x0312
PM_REMOVE = 0x0001
MOD_NOREPEAT = 0x4000
MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
ERROR_ALREADY_EXISTS = 183

# --------------------------------------------------------------------------- Win32 plumbing

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL
    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT,
    ]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE


def enable_dpi_awareness() -> None:
    """Per-monitor DPI awareness, so screen pixels, Tk and mss all agree."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def ensure_single_instance():
    handle = kernel32.CreateMutexW(None, False, "Local\\SnapTextPoC")
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        sys.exit("SnapText PoC is already running.")
    return handle  # keep a reference for the life of the process


def parse_hotkey(spec: str) -> tuple[int, int]:
    """'ctrl+alt+t' -> (modifier flags, virtual-key code)."""
    mods, vk = 0, None
    for part in (p.strip().lower() for p in spec.split("+") if p.strip()):
        if part in MODIFIERS:
            mods |= MODIFIERS[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = 0x70 + int(part[1:]) - 1
        else:
            raise ValueError(f"unknown key {part!r} in hotkey {spec!r}")
    if vk is None or mods == 0:
        raise ValueError(f"hotkey {spec!r} needs at least one modifier and one key")
    return mods, vk


def _global_alloc(data: bytes):
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        raise OSError("GlobalAlloc failed")
    pointer = kernel32.GlobalLock(handle)
    ctypes.memmove(pointer, data, len(data))
    kernel32.GlobalUnlock(handle)
    return handle


def copy_to_clipboard(text: str, private: bool = False) -> None:
    """Put Unicode text on the clipboard. With private=True, ask Windows to keep
    it out of clipboard history (Win+V) and cloud clipboard sync."""
    payload = (text + "\0").encode("utf-16-le")
    for _ in range(20):  # another app may hold the clipboard for a moment
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise OSError("could not open the clipboard")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, _global_alloc(payload)):
            raise OSError("SetClipboardData failed")
        if private:
            flag = struct.pack("<I", 0)
            for name in (
                "ExcludeClipboardContentFromMonitorProcessing",
                "CanIncludeInClipboardHistory",
                "CanUploadToCloudClipboard",
            ):
                user32.SetClipboardData(user32.RegisterClipboardFormatW(name), _global_alloc(flag))
    finally:
        user32.CloseClipboard()


# --------------------------------------------------------------------------- capture + overlay

def grab_virtual_screen() -> tuple[Image.Image, int, int]:
    """Frozen screenshot of every monitor. Returns (image, left, top) of the virtual desktop."""
    import mss

    with mss.mss() as sct:
        monitor = sct.monitors[0]  # index 0 = bounding box of all monitors
        raw = sct.grab(monitor)
        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    return image, monitor["left"], monitor["top"]


def select_region(shot: Image.Image, left: int, top: int):
    """Show the frozen, dimmed desktop and let the user drag a rectangle.

    Returns (box, shown_at): box is (x1, y1, x2, y2) in screenshot pixels or None
    if cancelled; shown_at is the perf_counter() time the overlay was on screen.
    """
    import tkinter as tk
    from PIL import ImageTk

    width, height = shot.size
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    # "+-1920" is how Tk spells a negative absolute position (monitors left of primary).
    root.geometry(f"{width}x{height}+{left}+{top}")

    photo = ImageTk.PhotoImage(ImageEnhance.Brightness(shot).enhance(0.45))
    canvas = tk.Canvas(root, width=width, height=height, highlightthickness=0,
                       cursor="crosshair", bg="black")
    canvas.image = photo  # keep a reference so Tk does not garbage-collect it
    canvas.pack()
    canvas.create_image(0, 0, image=photo, anchor="nw")

    state = {"start": None, "rect": None, "label": None, "box": None}

    def clamp(value, high):
        return max(0, min(value, high))

    def finish(box=None):
        state["box"] = box
        root.destroy()

    def on_press(event):
        state["start"] = (event.x, event.y)
        state["rect"] = canvas.create_rectangle(event.x, event.y, event.x, event.y,
                                                outline="#4da3ff", width=2)
        state["label"] = canvas.create_text(event.x + 8, event.y + 8, anchor="nw",
                                            fill="white", text="")

    def on_drag(event):
        if state["start"] is None:
            return
        x0, y0 = state["start"]
        canvas.coords(state["rect"], x0, y0, event.x, event.y)
        canvas.coords(state["label"], event.x + 8, event.y + 8)
        canvas.itemconfigure(state["label"], text=f"{abs(event.x - x0)} x {abs(event.y - y0)}")

    def on_release(event):
        if state["start"] is None:
            return finish()
        x0, y0 = state["start"]
        x1, x2 = sorted((clamp(x0, width), clamp(event.x, width)))
        y1, y2 = sorted((clamp(y0, height), clamp(event.y, height)))
        big_enough = (x2 - x1) >= 6 and (y2 - y1) >= 6
        finish((x1, y1, x2, y2) if big_enough else None)

    root.bind("<Escape>", lambda _e: finish())
    canvas.bind("<ButtonPress-3>", lambda _e: finish())
    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)

    root.update()
    shown_at = time.perf_counter()
    root.focus_force()
    root.mainloop()
    return state["box"], shown_at


# --------------------------------------------------------------------------- preprocessing

def pick_scale(size: tuple[int, int]) -> int:
    """Upscale small crops: OCR engines do much better with taller glyphs."""
    width, height = size
    scale = 3 if height < 100 else 2 if height < 300 else 1
    while scale > 1 and width * scale > 5000:
        scale -= 1
    return scale


def otsu_threshold(gray: Image.Image) -> int:
    hist = gray.histogram()[:256]
    total = sum(hist)
    sum_all = sum(i * count for i, count in enumerate(hist))
    sum_bg = weight_bg = 0
    best, threshold = 0.0, 127
    for t in range(256):
        weight_bg += hist[t]
        if weight_bg == 0:
            continue
        weight_fg = total - weight_bg
        if weight_fg == 0:
            break
        sum_bg += t * hist[t]
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_all - sum_bg) / weight_fg
        between = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
        if between > best:
            best, threshold = between, t
    return threshold


def preprocess(img: Image.Image, variant: str = "basic") -> Image.Image:
    """raw: untouched | basic: gray, upscale, auto-invert, autocontrast, margin |
    threshold: basic + Otsu black/white."""
    if variant == "raw":
        return img.convert("RGB")
    gray = ImageOps.grayscale(img)
    scale = pick_scale(gray.size)
    if scale > 1:
        gray = gray.resize((gray.width * scale, gray.height * scale), Image.LANCZOS)
    if ImageStat.Stat(gray).mean[0] < 110:  # dark background -> dark text on light
        gray = ImageOps.invert(gray)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    if variant == "threshold":
        cut = otsu_threshold(gray)
        gray = gray.point(lambda p: 255 if p > cut else 0)
    return ImageOps.expand(gray, border=10 * scale, fill=gray.getpixel((0, 0)))


def clean_text(text: str) -> str:
    """Drop form feeds and blank edges; keep inner line breaks and indentation."""
    lines = [ln.rstrip() for ln in text.replace("\f", "").replace("\r\n", "\n").split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def layout_lines(lines) -> str:
    """Rebuild indentation and word gaps from word positions (meant for monospace code).

    lines: one list per OCR line of (left_px, width_px, text) tuples; an empty list
    marks a blank line. The character-cell width is the median distance between the
    starts of neighbouring words divided by (letters + one space), which is more
    accurate than glyph widths because it includes side bearings.
    """
    rows = [sorted(line) for line in lines]
    pitches = [(b[0] - a[0]) / (len(a[2]) + 1)
               for row in rows for a, b in zip(row, row[1:]) if len(a[2]) >= 2]
    if not pitches:  # no multi-word lines: fall back to glyph widths
        pitches = [w / max(len(t), 1) for row in rows for (_, w, t) in row]
    if not pitches:
        return ""
    cell = statistics.median(pitches)
    base = min(row[0][0] for row in rows if row)
    out = []
    for row in rows:
        if not row:
            out.append("")
            continue
        text = " " * round((row[0][0] - base) / cell)
        for i, (left, _width, word) in enumerate(row):
            if i:
                prev_left, _w, prev_word = row[i - 1]
                text += " " * max(1, round((left - prev_left) / cell) - len(prev_word))
            text += word
        out.append(text)
    return "\n".join(out)


# --------------------------------------------------------------------------- OCR engines

class OcrEngine:
    """The interface the real app will keep: image in, text out."""

    name = "base"

    def recognize(self, img: Image.Image) -> str:
        raise NotImplementedError


class TesseractEngine(OcrEngine):
    name = "tesseract"

    def __init__(self, lang: str = "eng", psm: int = 6, cmd: str | None = None,
                 keep_layout: bool = False):
        import pytesseract

        default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
        if cmd:
            pytesseract.pytesseract.tesseract_cmd = cmd
        elif default.exists():
            pytesseract.pytesseract.tesseract_cmd = str(default)
        pytesseract.get_tesseract_version()  # raises if the binary is missing
        self._pt = pytesseract
        self.lang = lang
        self.keep_layout = keep_layout
        self.config = f"--oem 1 --psm {psm} -c preserve_interword_spaces=1"

    def recognize(self, img: Image.Image) -> str:
        if not self.keep_layout:
            return clean_text(self._pt.image_to_string(img, lang=self.lang, config=self.config))
        # Tesseract drops leading indentation, so rebuild it from word boxes.
        data = self._pt.image_to_data(img, lang=self.lang, config=self.config,
                                      output_type=self._pt.Output.DICT)
        rows, current_key, last_par = [], None, None
        for i, text in enumerate(data["text"]):
            if data["level"][i] != 5 or not text.strip() or float(data["conf"][i]) < 0:
                continue
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            par = key[:2]
            if key != current_key:
                if last_par is not None and par != last_par:
                    rows.append([])  # blank line between paragraphs / blocks
                rows.append([])
                current_key, last_par = key, par
            rows[-1].append((data["left"][i], data["width"][i], text))
        return clean_text(layout_lines(rows))


def _winrt_modules():
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics import imaging
        from winrt.windows.media import ocr
        from winrt.windows.storage import streams
    except ImportError:  # older projection package
        from winsdk.windows.globalization import Language
        from winsdk.windows.graphics import imaging
        from winsdk.windows.media import ocr
        from winsdk.windows.storage import streams
    return ocr, imaging, streams, Language


class WindowsOcrEngine(OcrEngine):
    """Windows.Media.Ocr: built in, offline, uses installed Windows language packs."""

    name = "windows"

    def __init__(self, lang_tag: str | None = None, keep_layout: bool = False):
        self.keep_layout = keep_layout
        if not IS_WINDOWS:
            raise RuntimeError("Windows OCR only exists on Windows")
        ocr, self._imaging, self._streams, Language = _winrt_modules()
        if lang_tag:
            self._engine = ocr.OcrEngine.try_create_from_language(Language(lang_tag))
        else:
            self._engine = ocr.OcrEngine.try_create_from_user_profile_languages()
        if self._engine is None:
            raise RuntimeError("no Windows OCR language pack installed for that language")
        try:
            self._max_dim = int(ocr.OcrEngine.max_image_dimension)
        except Exception:
            self._max_dim = 10000

    def recognize(self, img: Image.Image) -> str:
        if max(img.size) > self._max_dim:
            factor = self._max_dim / max(img.size)
            img = img.resize((int(img.width * factor), int(img.height * factor)), Image.LANCZOS)
        buffer = io.BytesIO()
        img.save(buffer, "PNG")
        return clean_text(asyncio.run(self._recognize_async(buffer.getvalue())))

    async def _recognize_async(self, png: bytes) -> str:
        stream = self._streams.InMemoryRandomAccessStream()
        writer = self._streams.DataWriter(stream)
        writer.write_bytes(bytearray(png))
        await writer.store_async()
        writer.detach_stream()
        stream.seek(0)
        decoder = await self._imaging.BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async(
            self._imaging.BitmapPixelFormat.BGRA8, self._imaging.BitmapAlphaMode.PREMULTIPLIED
        )
        result = await self._engine.recognize_async(bitmap)
        if self.keep_layout:
            rows = [[(w.bounding_rect.x, w.bounding_rect.width, w.text) for w in line.words]
                    for line in result.lines]
            return layout_lines(rows)
        return "\n".join(line.text for line in result.lines)


def build_engines(choice: str, args) -> list[OcrEngine]:
    """'auto' returns the first engine that loads; 'all' returns every one that loads."""
    wanted = ["windows", "tesseract"] if choice in ("auto", "all") else [choice]
    engines: list[OcrEngine] = []
    for name in wanted:
        try:
            if name == "windows":
                engines.append(WindowsOcrEngine(args.win_lang, args.keep_layout))
            else:
                engines.append(TesseractEngine(args.lang, args.psm, args.tesseract_cmd, args.keep_layout))
        except Exception as exc:  # missing package, binary or language pack
            print(f"[skip] {name} engine unavailable: {exc}")
            continue
        if choice == "auto":
            break
    return engines


# --------------------------------------------------------------------------- one capture

def capture_flow(engine: OcrEngine, args, hotkey_at: float) -> None:
    shot, left, top = grab_virtual_screen()
    box, shown_at = select_region(shot, left, top)
    if box is None:
        print("cancelled")
        return

    released_at = time.perf_counter()
    crop = shot.crop(box)
    prepared = preprocess(crop, args.variant)
    prepared_at = time.perf_counter()
    text = engine.recognize(prepared)
    ocr_done_at = time.perf_counter()

    if args.save_dir:
        out = Path(args.save_dir)
        out.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        crop.save(out / f"capture_{stamp}.png")
        (out / f"capture_{stamp}.txt").write_text(text, encoding="utf-8")

    if not text.strip():
        print("no text found; clipboard left unchanged")
        if IS_WINDOWS:
            import winsound
            winsound.MessageBeep(0x10)
        return

    copy_to_clipboard(text, args.private_clipboard)
    done_at = time.perf_counter()
    if IS_WINDOWS:
        import winsound
        winsound.MessageBeep(0x0)

    ms = lambda a, b: f"{(b - a) * 1000:5.0f} ms"
    print("-" * 60)
    print(text if len(text) <= 400 else text[:400] + " ...")
    print("-" * 60)
    print(f"hotkey -> overlay visible : {ms(hotkey_at, shown_at)}")
    print(f"crop + preprocess ({args.variant:9}): {ms(released_at, prepared_at)}")
    print(f"OCR ({engine.name:9})            : {ms(prepared_at, ocr_done_at)}")
    print(f"clipboard                 : {ms(ocr_done_at, done_at)}")
    print(f"release -> clipboard      : {ms(released_at, done_at)}   (budget: 1000 ms)")
    print(f"region {crop.size[0]}x{crop.size[1]} px, {len(text)} chars, "
          f"virtual desktop {shot.size[0]}x{shot.size[1]} at ({left},{top})")


def run_hotkey_loop(engine: OcrEngine, args) -> None:
    mods, vk = parse_hotkey(args.hotkey)
    if not user32.RegisterHotKey(None, HOTKEY_ID, mods | MOD_NOREPEAT, vk):
        code = ctypes.get_last_error()
        hint = " (another app already owns that combination)" if code == ERROR_HOTKEY_ALREADY_REGISTERED else ""
        sys.exit(f"RegisterHotKey failed with error {code}{hint}. Try --hotkey with another combo.")
    print(f"SnapText PoC ready. Engine: {engine.name}. Press {args.hotkey} anywhere. Ctrl+C to quit.")
    print("Tip: also try it while an elevated (administrator) window has focus.")
    msg = wintypes.MSG()
    try:
        while True:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    hotkey_at = time.perf_counter()
                    try:
                        capture_flow(engine, args, hotkey_at)
                    except Exception as exc:  # keep the loop alive whatever goes wrong
                        print(f"capture failed: {exc!r}")
                    while user32.PeekMessageW(ctypes.byref(msg), None, WM_HOTKEY, WM_HOTKEY, PM_REMOVE):
                        pass  # drop hotkey presses queued while we were busy
            time.sleep(0.01)
    except KeyboardInterrupt:
        print("bye")
    finally:
        user32.UnregisterHotKey(None, HOTKEY_ID)


# --------------------------------------------------------------------------- benchmark

def normalise(text: str) -> str:
    return " ".join(text.split())


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def char_accuracy(truth: str, hypothesis: str) -> float:
    if not truth:
        return 1.0 if not hypothesis else 0.0
    return max(0.0, 1.0 - levenshtein(truth, hypothesis) / len(truth))


def indent_score(truth_raw: str, text: str):
    """Share of non-empty ground-truth lines whose indentation the output matches.
    None when the ground truth has no indented lines."""
    expected = [ln for ln in truth_raw.splitlines() if ln.strip()]
    if not any(ln[0].isspace() for ln in expected):
        return None
    got = [ln for ln in text.splitlines() if ln.strip()]
    lead = lambda ln: len(ln) - len(ln.lstrip())
    return sum(lead(a) == lead(b) for a, b in zip(expected, got)) / len(expected)


def run_bench(folder: str, engines: list[OcrEngine], variants, out_dir: str) -> None:
    images = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in IMAGE_EXTS)
    if not images:
        sys.exit(f"no images found in {folder}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    for engine in engines:  # first call loads models; keep it out of the timings
        try:
            engine.recognize(Image.new("L", (80, 30), 255))
        except Exception:
            pass

    rows = []
    for path in images:
        truth_file = path.with_suffix(".txt")
        truth_raw = truth_file.read_text(encoding="utf-8") if truth_file.exists() else None
        truth = normalise(truth_raw) if truth_raw is not None else None
        image = Image.open(path).convert("RGB")
        for engine in engines:
            for variant in variants:
                start = time.perf_counter()
                try:
                    text, error = engine.recognize(preprocess(image, variant)), ""
                except Exception as exc:
                    text, error = "", repr(exc)
                ms = (time.perf_counter() - start) * 1000
                acc = char_accuracy(truth, normalise(text)) if truth is not None else None
                ind = indent_score(truth_raw, text) if truth_raw is not None else None
                (out / f"{path.stem}.{engine.name}.{variant}.txt").write_text(text, encoding="utf-8")
                rows.append({"image": path.name, "engine": engine.name, "variant": variant,
                             "ms": round(ms), "accuracy": "" if acc is None else round(acc, 4),
                             "indent": "" if ind is None else round(ind, 4), "error": error})
                shown = "  n/a " if acc is None else f"{acc * 100:5.1f}%"
                tail = "" if ind is None else f"indent {ind * 100:3.0f}%"
                print(f"{path.name:30} {engine.name:10} {variant:10} {ms:6.0f} ms  {shown}  {tail} {error}")

    with open(out / "results.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    print("\nSUMMARY (mean accuracy over images with ground truth, median latency)")
    print(f"{'engine':10} {'variant':10} {'images':>6} {'mean acc':>9} {'worst':>7} {'indent':>7} {'median ms':>10}")
    for engine in engines:
        for variant in variants:
            group = [r for r in rows if r["engine"] == engine.name and r["variant"] == variant]
            scored = [r["accuracy"] for r in group if r["accuracy"] != ""]
            mean = f"{statistics.mean(scored) * 100:8.1f}%" if scored else "      n/a"
            worst = f"{min(scored) * 100:6.1f}%" if scored else "    n/a"
            indents = [r["indent"] for r in group if r["indent"] != ""]
            indent = f"{statistics.mean(indents) * 100:6.0f}%" if indents else "    n/a"
            print(f"{engine.name:10} {variant:10} {len(group):6d} {mean} {worst} {indent} "
                  f"{statistics.median(r['ms'] for r in group):10.0f}")
    print(f"\nPer-image outputs and results.csv are in {out}/")


# --------------------------------------------------------------------------- main

def main() -> None:
    parser = argparse.ArgumentParser(description="SnapText Phase 0 proof of concept")
    parser.add_argument("--hotkey", default="ctrl+alt+t", help="e.g. ctrl+shift+f9 (default ctrl+alt+t)")
    parser.add_argument("--engine", choices=["auto", "windows", "tesseract", "all"], default="auto")
    parser.add_argument("--variant", choices=VARIANTS, default="basic", help="preprocessing variant")
    parser.add_argument("--lang", default="eng", help="Tesseract language code")
    parser.add_argument("--win-lang", default=None, help="Windows OCR language tag, e.g. en-US")
    parser.add_argument("--psm", type=int, default=6, help="Tesseract page segmentation mode")
    parser.add_argument("--tesseract-cmd", default=None, help="path to tesseract.exe")
    parser.add_argument("--keep-layout", action="store_true",
                        help="rebuild indentation/word gaps from word positions (code mode, monospace text)")
    parser.add_argument("--once", action="store_true", help="capture once now instead of waiting for the hotkey")
    parser.add_argument("--save-dir", default=None, help="save each crop and its OCR text here")
    parser.add_argument("--private-clipboard", action="store_true",
                        help="exclude copies from Windows clipboard history and cloud sync")
    parser.add_argument("--bench", metavar="DIR", help="benchmark engines x variants on DIR/*.png with .txt truth")
    parser.add_argument("--bench-out", default="bench_out")
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    if args.bench:
        engines = build_engines("all" if args.engine == "auto" else args.engine, args)
        if not engines:
            sys.exit("no OCR engine could be loaded")
        run_bench(args.bench, engines, VARIANTS, args.bench_out)
        return

    if not IS_WINDOWS:
        sys.exit("Hotkey and capture modes only run on Windows 10/11 (--bench works anywhere).")

    enable_dpi_awareness()
    engines = build_engines(args.engine if args.engine != "all" else "auto", args)
    if not engines:
        sys.exit("no OCR engine could be loaded; see the [skip] messages above")
    engine = engines[0]

    if args.once:
        capture_flow(engine, args, time.perf_counter())
    else:
        _mutex = ensure_single_instance()
        run_hotkey_loop(engine, args)


if __name__ == "__main__":
    main()