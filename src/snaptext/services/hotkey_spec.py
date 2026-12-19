"""Hotkey spec parsing/formatting and Win32 constants (no Qt dependency)."""

from __future__ import annotations

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
HOTKEY_ID = 0x5EA7
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

MODIFIERS = {
    "alt": MOD_ALT,
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "windows": MOD_WIN,
}
_MODIFIER_ORDER = (
    ("Ctrl", MOD_CONTROL),
    ("Alt", MOD_ALT),
    ("Shift", MOD_SHIFT),
    ("Win", MOD_WIN),
)


class HotkeyError(RuntimeError):
    """Base error for global hotkey failures."""


class HotkeyConflictError(HotkeyError):
    """The requested combination is already registered by another application."""


def parse_hotkey(spec: str) -> tuple[int, int]:
    """Parse ``'ctrl+alt+t'`` into ``(modifier flags, virtual-key code)``."""
    if not isinstance(spec, str) or not spec.strip():
        raise ValueError("hotkey must be a non-empty string")

    mods = 0
    vk: int | None = None
    parts = [part.strip().lower() for part in spec.split("+") if part.strip()]
    if not parts:
        raise ValueError(f"hotkey {spec!r} is empty")

    for part in parts:
        if part in MODIFIERS:
            mods |= MODIFIERS[part]
            continue
        key = _parse_key(part, spec)
        if vk is not None:
            raise ValueError(f"hotkey {spec!r} has more than one non-modifier key")
        vk = key

    if mods == 0:
        raise ValueError(f"hotkey {spec!r} needs at least one modifier")
    if vk is None:
        raise ValueError(f"hotkey {spec!r} needs a key")
    return mods, vk


def _parse_key(part: str, spec: str) -> int:
    if len(part) == 1 and part.isascii() and part.isalnum():
        return ord(part.upper())
    if part.startswith("f") and part[1:].isdigit():
        number = int(part[1:])
        if 1 <= number <= 24:
            return 0x70 + number - 1
    raise ValueError(f"unknown key {part!r} in hotkey {spec!r}")


def _vk_to_name(vk: int) -> str:
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x70 + 1}"
    raise ValueError(f"unsupported hotkey virtual key {vk:#x}")


def format_hotkey(spec: str) -> str:
    """Canonical display form, e.g. ``'ctrl+alt+t'`` -> ``'Ctrl+Alt+T'``."""
    mods, vk = parse_hotkey(spec)
    parts = [name for name, flag in _MODIFIER_ORDER if mods & flag]
    parts.append(_vk_to_name(vk))
    return "+".join(parts)


def register_with_prompt(service, spec: str, prompt) -> str | None:
    """Register ``spec``, prompting for another combo on conflict or bad input.

    ``prompt`` is called with a human-readable message and returns a new spec,
    or a falsy value to cancel. Returns the registered spec, or ``None`` when
    cancelled (any previously registered hotkey stays in place). Fatal errors
    such as running off Windows are re-raised.
    """
    candidate = spec
    while True:
        try:
            service.register(candidate)
            return candidate
        except HotkeyConflictError:
            message = (
                f"{format_hotkey(candidate)} is already in use by another application. "
                "Enter another hotkey combination (for example ctrl+alt+y):"
            )
        except ValueError as exc:
            message = f"Invalid hotkey: {exc}"
        except HotkeyError:
            raise
        if prompt is None:
            return None
        replacement = prompt(message)
        if not replacement:
            return None
        candidate = replacement
