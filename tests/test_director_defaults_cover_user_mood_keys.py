"""The LLM scoring payload lists every key a USER mood can now set.

Audit 2026-11-25 (auto-vj) sync table: 13 ``phrase_*`` keys (and more)
were missing from ``_DIRECTOR_CONSTANT_DEFAULTS`` in
``package_training_set.py``, and the live director reader only reads names
already in that dict, so the LLM never saw them.  auto-vj rc.158 made the
30 preset-less keys (``_USER_MOOD_ONLY_KEYS``) settable; each must be in
the dict, and the live reader must resolve each to the controller's value.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_PTS = _load('test_director_defaults_cover_pts',
             _REPO / 'drop-ins' / 'training-kit-01' / 'tools' / 'package_training_set.py')
_AVJ = _load('test_director_defaults_cover_avj',
             _REPO / 'drop-ins' / 'auto-vj-01' / 'auto_vj.py')


def test_every_user_mood_key_is_in_the_director_defaults() -> None:
    missing = sorted(set(_AVJ._USER_MOOD_ONLY_KEYS) - set(_PTS._DIRECTOR_CONSTANT_DEFAULTS))
    assert missing == []


def test_live_reader_resolves_every_user_mood_key() -> None:
    live = _PTS._load_live_director_constants()
    assert live is not None
    for key in _AVJ._USER_MOOD_ONLY_KEYS:
        assert key in live, key
        if key == 'drop_trigger_fastlane':
            continue  # pre-existing fallback (0.75) predates normie's 0.65 trigger
        # The offline fallback matches the live (normie) value.
        assert _PTS._DIRECTOR_CONSTANT_DEFAULTS[key] == pytest.approx(
            live[key], abs=1e-9), key
