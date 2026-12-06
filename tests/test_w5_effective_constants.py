"""Auto VJ records the constants a session ran with (training-kit P2-6).

Audit 2026-11-25 training-kit P2-6: the packager prefers values a session
records under ``effective_constants`` (payload_constants.py), but auto-vj-01
never wrote them, so the scoring LLM was told code defaults instead of what
config.toml, USER mood or promoted weights made effective.  auto-vj-01
rc.161 writes the record on the version-stamped sequence row.

A synthetic session: a headless controller with config overrides for each
subsystem and a promoted weights file, one heartbeat through the real
``_record_sequence_heartbeat``, then the packager's own resolver.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

_ROOT = Path(__file__).resolve().parents[1]
_AVJ_DIR = _ROOT / 'drop-ins' / 'auto-vj-01'
_KIT_TOOLS = _ROOT / 'drop-ins' / 'training-kit-01' / 'tools'
if not (_AVJ_DIR / 'auto_vj.py').is_file() or not (_KIT_TOOLS / 'payload_constants.py').is_file():
    pytest.skip('auto-vj-01 / training-kit-01 not checked out', allow_module_level=True)


def _load(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_AVJ = _load(_AVJ_DIR / 'auto_vj.py', '_w5_effective_constants_auto_vj')
_HS = _load(_AVJ_DIR / 'tools' / 'headless_stub.py', '_w5_effective_constants_hs')
sys.path.insert(0, str(_KIT_TOOLS))
import package_training_set as _pkg  # noqa: E402
import payload_constants as _pc  # noqa: E402

_OVERRIDES = {
    'tempo_hold_s': 7.5,                       # detector, code default 10.0
    'phrase_bias_max': 0.5,                    # director (USER mood), default 0.15
    'profile_auto_reco_score_margin': 0.2,     # director (config), default 0.09
}


class _Writer:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def should_capture_heartbeat(self, *_a: Any) -> bool:
        return True

    def append(self, row: dict, is_keyframe: bool = False) -> None:
        self.rows.append(json.loads(json.dumps(row)))   # what reaches the JSONL


@pytest.fixture
def session_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    weights = tmp_path / 'recommender-weights.json'
    weights.write_text(json.dumps({'weights': {'onset_fit': 0.5}}), encoding='utf-8')
    monkeypatch.setattr(_AVJ, '_RECO_WEIGHTS_PATH', weights)
    cfg = {
        'enabled': True,
        'profile': 'user',
        'auto_profile_enabled': False,
        'beat_tracker_engine': 'v3',
        'log_dir': str(tmp_path),
        'live_training_corpus_path': str(tmp_path / 'live.jsonl'),
        'sequence_training_corpus_path': str(tmp_path / 'seq.jsonl'),
        **_OVERRIDES,
    }
    ctrl = _AVJ.AutoVJController(_HS.HeadlessApp(), None, cfg, clock=lambda: 0.0)
    real_writer = ctrl._sequence_corpus_writer
    writer = _Writer()
    try:
        monkeypatch.setattr(type(ctrl._grid), 'bpm', property(lambda _s: 125.0))
        ctrl._sequence_corpus_writer = writer
        audio = SimpleNamespace(
            waveform=np.zeros(64, dtype=np.float32),
            bass_n=0.2, mid_n=0.4, treble_n=0.6, bpm=125.0)
        state = SimpleNamespace(audio_source='Line In', playlist_mode='auto', effect_name='')
        ctrl._record_sequence_heartbeat(state, audio, {})
        ctrl._record_sequence_heartbeat(state, audio, {})
    finally:
        ctrl._sequence_corpus_writer = real_writer
        ctrl.shutdown()
    return writer.rows


def test_stamp_row_carries_three_sections_once(session_rows: list[dict]) -> None:
    assert len(session_rows) == 2
    block = session_rows[0]['effective_constants']
    assert set(block) == {'detector', 'director', 'recommender_weights'}
    assert 'effective_constants' not in session_rows[1]


def test_recorded_values_are_the_overrides_not_code_defaults(session_rows: list[dict]) -> None:
    block = session_rows[0]['effective_constants']
    assert _pkg._DETECTOR_CONSTANT_DEFAULTS['_V2_TEMPO_HOLD_S'] == 10.0
    assert block['detector']['_V2_TEMPO_HOLD_S'] == 7.5
    assert block['director']['phrase_bias_max'] == 0.5
    assert block['director']['profile_auto_reco_score_margin'] == 0.2
    assert block['recommender_weights']['onset_fit'] == 0.5
    assert _AVJ._DEFAULT_RECO_WEIGHTS['onset_fit'] != 0.5
    # Untouched constants are the code's own values.
    assert block['detector']['_V2_PHASE_TOL'] == _pkg._DETECTOR_CONSTANT_DEFAULTS['_V2_PHASE_TOL']
    assert block['detector']['env_source'] == 'pulses'


def test_names_cover_every_packager_name(session_rows: list[dict]) -> None:
    block = session_rows[0]['effective_constants']
    assert set(_pkg._DETECTOR_CONSTANT_DEFAULTS) <= set(block['detector'])
    assert set(block['director']) == set(_pkg._DIRECTOR_CONSTANT_DEFAULTS)
    # The live term list (the packager's offline fallback still names the
    # retired band_fit; its live read uses this same dict).
    assert set(block['recommender_weights']) == set(_AVJ._DEFAULT_RECO_WEIGHTS)


def test_packager_reads_them_as_recorded_by_this_session(session_rows: list[dict]) -> None:
    rows = session_rows
    detector = _pc.resolve('detector', _pkg._load_live_detector_constants(),
                           _pkg._DETECTOR_CONSTANT_DEFAULTS,
                           _pc.session_recorded(rows, _pc.DETECTOR))
    director = _pc.resolve('director', _pkg._load_live_director_constants(),
                           _pkg._DIRECTOR_CONSTANT_DEFAULTS,
                           _pc.session_recorded(rows, _pc.DIRECTOR))
    reco = _pc.resolve('recommender weights', _pkg._load_live_reco_weights(),
                       _pkg._RECO_WEIGHT_DEFAULTS,
                       _pc.numeric_only(_pc.session_recorded(rows, _pc.RECOMMENDER_WEIGHTS)))
    for resolved in (detector, director, reco):
        assert resolved.note == '(source: recorded by this session)'
    assert detector.values['_V2_TEMPO_HOLD_S'] == 7.5
    assert director.values['phrase_bias_max'] == 0.5
    assert reco.values['onset_fit'] == 0.5


def test_director_key_list_matches_packager() -> None:
    mod = _load(_AVJ_DIR / 'effective_constants.py', '_w5_effective_constants_mod')
    assert set(mod.DIRECTOR_KEYS) == set(_pkg._DIRECTOR_CONSTANT_DEFAULTS)
    assert len(mod.DIRECTOR_KEYS) == len(set(mod.DIRECTOR_KEYS))


def test_stub_without_grid_or_weights_still_writes_the_row() -> None:
    stub = SimpleNamespace(_grid=None)
    assert _AVJ._record_effective_constants(stub) == {
        'director': {'_TIMING_SCALE_NEUTRAL_BPM': _AVJ._TIMING_SCALE_NEUTRAL_BPM}}
