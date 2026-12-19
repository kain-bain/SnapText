from __future__ import annotations

import pytest

from snaptext.services.hotkey_spec import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    MOD_WIN,
    HotkeyConflictError,
    HotkeyError,
    format_hotkey,
    parse_hotkey,
    register_with_prompt,
)


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("ctrl+alt+t", (MOD_CONTROL | MOD_ALT, ord("T"))),
        ("Ctrl + Alt + T", (MOD_CONTROL | MOD_ALT, ord("T"))),
        ("control+shift+9", (MOD_CONTROL | MOD_SHIFT, ord("9"))),
        ("win+alt+f12", (MOD_WIN | MOD_ALT, 0x7B)),
        ("windows+f24", (MOD_WIN, 0x87)),
        ("alt+ctrl+win+shift+x", (MOD_ALT | MOD_CONTROL | MOD_WIN | MOD_SHIFT, ord("X"))),
    ],
)
def test_parse_hotkey(spec: str, expected: tuple[int, int]) -> None:
    assert parse_hotkey(spec) == expected


@pytest.mark.parametrize(
    "spec",
    ["", "   ", "t", "ctrl", "ctrl+alt", "ctrl+alt+tt", "ctrl+alt+!", "ctrl+alt+f0", "hyper+x"],
)
def test_parse_hotkey_rejects_invalid_specs(spec: str) -> None:
    with pytest.raises(ValueError):
        parse_hotkey(spec)


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("ctrl+alt+t", "Ctrl+Alt+T"),
        ("alt+ctrl+shift+win+x", "Ctrl+Alt+Shift+Win+X"),
        ("windows+f7", "Win+F7"),
        ("SHIFT+1", "Shift+1"),
    ],
)
def test_format_hotkey_canonical_order(spec: str, expected: str) -> None:
    assert format_hotkey(spec) == expected


def test_constants_match_win32_values() -> None:
    assert MOD_ALT == 0x0001
    assert MOD_CONTROL == 0x0002
    assert MOD_SHIFT == 0x0004
    assert MOD_WIN == 0x0008
    assert MOD_NOREPEAT == 0x4000


class FakeService:
    def __init__(self, errors: list[Exception] | None = None) -> None:
        self.errors = list(errors or [])
        self.attempts: list[str] = []
        self.registered: str | None = None

    def register(self, spec: str) -> None:
        self.attempts.append(spec)
        if self.errors:
            raise self.errors.pop(0)
        self.registered = spec


def test_register_with_prompt_returns_initial_spec_on_success() -> None:
    service = FakeService()
    calls: list[str] = []

    result = register_with_prompt(service, "ctrl+alt+t", lambda msg: calls.append(msg) or None)

    assert result == "ctrl+alt+t"
    assert service.registered == "ctrl+alt+t"
    assert calls == []


def test_register_with_prompt_asks_again_on_conflict() -> None:
    service = FakeService([HotkeyConflictError("in use")])
    prompts: list[str] = []

    def prompt(message: str) -> str:
        prompts.append(message)
        return "ctrl+alt+y"

    result = register_with_prompt(service, "ctrl+alt+t", prompt)

    assert result == "ctrl+alt+y"
    assert service.attempts == ["ctrl+alt+t", "ctrl+alt+y"]
    assert service.registered == "ctrl+alt+y"
    assert len(prompts) == 1
    assert "Ctrl+Alt+T" in prompts[0]
    assert "already in use" in prompts[0]


def test_register_with_prompt_handles_invalid_spec_then_success() -> None:
    service = FakeService([ValueError("bad key"), ValueError("still bad")])
    prompts: list[str] = []

    def prompt(message: str) -> str:
        prompts.append(message)
        return "nonsense" if len(prompts) == 1 else "ctrl+shift+f4"

    result = register_with_prompt(service, "ctrl+alt+t", prompt)

    assert result == "ctrl+shift+f4"
    assert service.registered == "ctrl+shift+f4"
    assert len(prompts) == 2
    assert all("Invalid hotkey" in message for message in prompts)


def test_register_with_prompt_cancel_returns_none() -> None:
    service = FakeService([HotkeyConflictError("in use")])

    result = register_with_prompt(service, "ctrl+alt+t", lambda _msg: None)

    assert result is None
    assert service.registered is None


def test_register_with_prompt_without_prompt_returns_none_on_conflict() -> None:
    service = FakeService([HotkeyConflictError("in use")])

    assert register_with_prompt(service, "ctrl+alt+t", None) is None


def test_register_with_prompt_reraises_fatal_hotkey_error() -> None:
    service = FakeService([HotkeyError("only Windows")])
    calls: list[str] = []

    with pytest.raises(HotkeyError):
        register_with_prompt(service, "ctrl+alt+t", lambda msg: calls.append(msg) or None)

    assert calls == []
