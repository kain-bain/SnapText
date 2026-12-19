"""Windows.Media.Ocr backend (built-in, offline, default engine)."""

from __future__ import annotations

import asyncio
import io
import sys
from typing import Any

from PIL import Image

from snaptext.core.layout import clean_text, layout_lines
from snaptext.core.ocr.base import OcrEngine, OcrEngineUnavailable

IS_WINDOWS = sys.platform == "win32"


def _winrt_modules() -> tuple[Any, Any, Any, Any]:
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics import imaging
        from winrt.windows.media import ocr
        from winrt.windows.storage import streams
    except ImportError:
        try:  # older projection package
            from winsdk.windows.globalization import Language
            from winsdk.windows.graphics import imaging
            from winsdk.windows.media import ocr
            from winsdk.windows.storage import streams
        except ImportError as exc:
            raise OcrEngineUnavailable(f"WinRT OCR packages are not installed: {exc}") from exc
    return ocr, imaging, streams, Language


class WindowsOcrEngine(OcrEngine):
    """Windows.Media.Ocr: built in, offline, uses installed language packs."""

    name = "windows"

    def __init__(self, lang_tag: str | None = None, keep_layout: bool = False) -> None:
        self.keep_layout = keep_layout
        if not IS_WINDOWS:
            raise OcrEngineUnavailable("Windows OCR is only available on Windows")

        ocr, self._imaging, self._streams, Language = _winrt_modules()

        if lang_tag:
            engine = ocr.OcrEngine.try_create_from_language(Language(lang_tag))
        else:
            engine = ocr.OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            wanted = lang_tag or "the user profile"
            raise OcrEngineUnavailable(f"no Windows OCR language pack installed for {wanted}")

        self._engine = engine
        try:
            self._max_dim = int(ocr.OcrEngine.max_image_dimension)
        except Exception:
            self._max_dim = 10000

    def recognize(self, img: Image.Image) -> str:
        if max(img.size) > self._max_dim:
            factor = self._max_dim / max(img.size)
            img = img.resize(
                (int(img.width * factor), int(img.height * factor)), Image.Resampling.LANCZOS
            )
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
            self._imaging.BitmapPixelFormat.BGRA8,
            self._imaging.BitmapAlphaMode.PREMULTIPLIED,
        )
        result = await self._engine.recognize_async(bitmap)

        if self.keep_layout:
            rows = [
                [(word.bounding_rect.x, word.bounding_rect.width, word.text) for word in line.words]
                for line in result.lines
            ]
            return layout_lines(rows)
        return "\n".join(line.text for line in result.lines)
