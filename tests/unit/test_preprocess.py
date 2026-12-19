from __future__ import annotations

import pytest
from PIL import Image, ImageDraw

from snaptext.core.preprocess import VARIANTS, otsu_threshold, pick_scale, preprocess


def make_crop(width: int = 200, height: int = 200, bg: int = 240, fg: int = 20) -> Image.Image:
    img = Image.new("RGB", (width, height), (bg, bg, bg))
    draw = ImageDraw.Draw(img)
    draw.rectangle([width // 4, height // 3, 3 * width // 4, 2 * height // 3], fill=(fg, fg, fg))
    return img


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((200, 50), 3),
        ((2000, 50), 2),
        ((2600, 50), 1),
        ((200, 150), 2),
        ((200, 300), 1),
        ((3000, 300), 1),
    ],
)
def test_pick_scale(size: tuple[int, int], expected: int) -> None:
    assert pick_scale(size) == expected


def test_variants_constant() -> None:
    assert VARIANTS == ("raw", "basic", "threshold")


def test_raw_is_untouched_rgb() -> None:
    img = make_crop()
    out = preprocess(img, "raw")
    assert out.mode == "RGB"
    assert out.size == img.size
    assert out.getpixel((0, 0)) == img.getpixel((0, 0))


def test_unknown_variant_raises() -> None:
    with pytest.raises(ValueError):
        preprocess(make_crop(), "sharpen")


def test_basic_expands_with_border_and_converts_to_gray() -> None:
    img = make_crop(200, 200)
    out = preprocess(img, "basic")
    scale = pick_scale(img.size)
    expected = (200 * scale + 2 * 10 * scale, 200 * scale + 2 * 10 * scale)
    assert out.mode == "L"
    assert out.size == expected


def test_light_background_stays_light_text_dark() -> None:
    out = preprocess(make_crop(bg=240, fg=20), "basic")
    corner = out.getpixel((0, 0))
    center = out.getpixel((out.width // 2, out.height // 2))
    assert corner > 200
    assert center < 80
    assert corner > center


def test_dark_background_is_inverted() -> None:
    out = preprocess(make_crop(bg=20, fg=230), "basic")
    corner = out.getpixel((0, 0))
    center = out.getpixel((out.width // 2, out.height // 2))
    assert corner > 200
    assert center < 80
    assert corner > center


def test_threshold_has_only_black_and_white() -> None:
    out = preprocess(make_crop(), "threshold")
    assert out.mode == "L"
    nonzero = {value for value, count in enumerate(out.histogram()) if count}
    assert nonzero == {0, 255}


def test_otsu_threshold_separates_bimodal_image() -> None:
    img = Image.new("L", (100, 10), 20)
    right = Image.new("L", (100, 10), 230)
    img.paste(right, (100, 0))
    threshold = otsu_threshold(img)
    assert 20 <= threshold < 230


def test_otsu_threshold_uniform_image_returns_default() -> None:
    assert otsu_threshold(Image.new("L", (10, 10), 128)) == 127
