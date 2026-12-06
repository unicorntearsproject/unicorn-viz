"""With ``[midi] device = ""`` the APC must not be claimed at startup.

Regression test for the midi-controllers audit 2026-11-27, P2-7: preset
registration opened the USB path of any plugged APC, detached its kernel
driver and injected its events, even with MIDI disabled.  No hardware is
touched: the drop-in loader is replaced by a recorder.
"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

import pytest

import unicornviz.dropins as dropins
from unicornviz import app as app_module
from unicornviz.midi import MidiManager

_DROPIN = Path(__file__).parent.parent / 'drop-ins' / 'midi-controllers-01'
sys.path.insert(0, str(_DROPIN))
from controller_presets import register_all  # noqa: E402  (after sys.path manipulation)

_CLAIM = ('midi-controllers-01/apc_leds.py', '_claim_rawmidi_input_early')


@pytest.fixture
def loads(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Record every drop-in symbol register_all asks for; load nothing."""
    seen: list[tuple[str, str]] = []

    def _fake(path: str, name: str, *_a: object, **_k: object) -> None:
        seen.append((path, name))

    monkeypatch.setattr(dropins, 'load_dropin_symbol', _fake)
    return seen


def test_disabled_midi_skips_the_early_claim(loads: list[tuple[str, str]]) -> None:
    register_all(MidiManager, None, claim_device=False)
    assert _CLAIM not in loads


def test_enabled_midi_still_claims(loads: list[tuple[str, str]]) -> None:
    register_all(MidiManager, None)
    assert _CLAIM in loads


def test_core_passes_the_device_hint_to_registration() -> None:
    source = inspect.getsource(app_module)
    assert 'claim_device=bool(midi_device_hint)' in source
    hint_read = source.index("midi_device_hint = self.cfg.get('midi', 'device'")
    assert hint_read < source.index('claim_device=bool(midi_device_hint)')
