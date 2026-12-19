"""Image preprocessing for OCR.

Ported from the Phase 0 proof of concept. Three variants are supported:

* ``raw``       — the crop untouched (RGB).
* ``basic``     — grayscale, upscale small crops, auto-invert dark UI,
                  autocontrast, padding margin.
* ``threshold`` — ``basic`` followed by Otsu black/white binarization.
"""

from __future__ import annotations

from PIL import Image, ImageOps, ImageStat

VARIANTS = ("raw", "basic", "threshold")
PADDING = 10


def pick_scale(size: tuple[int, int]) -> int:
    """Pick an upscale factor for small crops.

    OCR engines do much better with taller glyphs. Small crops are upscaled,
    but the result is kept under 5000 px wide to avoid pathological inputs.
    """
    width, height = size
    scale = 3 if height < 100 else 2 if height < 300 else 1
    while scale > 1 and width * scale > 5000:
        scale -= 1
    return scale


def otsu_threshold(gray: Image.Image) -> int:
    """Return the Otsu threshold value for an ``L`` mode image."""
    hist = gray.histogram()[:256]
    total = sum(hist)
    if total == 0:
        return 127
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
    """Prepare a screenshot crop for OCR."""
    if variant not in VARIANTS:
        raise ValueError(f"unknown preprocessing variant {variant!r}; expected one of {VARIANTS}")

    if variant == "raw":
        return img.convert("RGB")

    gray = ImageOps.grayscale(img)
    scale = pick_scale(gray.size)
    if scale > 1:
        gray = gray.resize((gray.width * scale, gray.height * scale), Image.Resampling.LANCZOS)

    # Dark background (light text on dark UI) -> dark text on light.
    if ImageStat.Stat(gray).mean[0] < 110:
        gray = ImageOps.invert(gray)

    gray = ImageOps.autocontrast(gray, cutoff=1)

    if variant == "threshold":
        cut = otsu_threshold(gray)
        gray = gray.point(lambda p: 255 if p > cut else 0)

    # A quiet margin helps most OCR engines; reuse the background color.
    border = PADDING * scale
    return ImageOps.expand(gray, border=border, fill=gray.getpixel((0, 0)))
