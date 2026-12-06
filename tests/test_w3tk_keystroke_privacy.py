"""Regression tests for KeystrokeLogger privacy: audit 2026-11-25 P2-10.

Text typed into the banner editor, the CTA editor or a search box reached the
keystroke log one key per line, so it could be read back.  While a text-input
probe reports typing, key events are not written; action keys outside text
entry, and controller events, still are.  Real files in pytest's tmp dir.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / 'drop-ins' / 'training-kit-01' / 'keystroke_logger.py'
_SPEC = importlib.util.spec_from_file_location('w3tk_keystroke_logger', _PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)


def _lines(logs_dir: Path) -> list[dict]:
    (path,) = logs_dir.glob('keystrokes-*.log')
    return [json.loads(ln) for ln in path.read_text(encoding='utf-8').splitlines() if ln]


def test_typed_text_is_not_logged(tmp_path: Path) -> None:
    typing = [False]
    logger = _MOD.KeystrokeLogger(True, logs_dir=tmp_path, text_input_active=lambda: typing[0])

    logger.log_key('N', 'Plasma')
    typing[0] = True
    for ch in 'HUNTER2':
        logger.log_key(ch, 'Plasma', modifiers=['SHIFT'])
    typing[0] = False
    logger.log_key('B', 'Plasma')
    logger.close()

    assert [e['key'] for e in _lines(tmp_path)] == ['N', 'B']


def test_midi_events_are_still_logged_while_typing(tmp_path: Path) -> None:
    logger = _MOD.KeystrokeLogger(True, logs_dir=tmp_path, text_input_active=lambda: True)

    logger.log_midi('note:36', action='next_effect')
    logger.close()

    assert [e['ctrl'] for e in _lines(tmp_path)] == ['note:36']


def test_a_failing_probe_drops_the_key(tmp_path: Path) -> None:
    """Fail closed: if the probe cannot say, the key is not stored."""
    def _broken() -> bool:
        raise RuntimeError('probe failed')

    logger = _MOD.KeystrokeLogger(True, logs_dir=tmp_path, text_input_active=_broken)
    logger.log_key('X', 'Plasma')
    logger.close()

    assert _lines(tmp_path) == []
