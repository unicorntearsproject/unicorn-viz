"""Regression tests for the LLM scoring prompt: audit 2026-11-25 P2-4, P2-5, P2-6.

P2-4: fixed text stated three recommender weights that contradicted the live
weights in the same prompt.  P2-5: the prompt said no genre tag was sent
while live_corpus_snapshot carried one.  P2-6: the "current" constants were
code defaults, not what the session ran with, and a failed reader fell back
silently.  No LLM is called: these tests only build the prompt text.
"""
from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

_SCRIPT_PATH = (
    Path(__file__).resolve().parents[1]
    / 'drop-ins' / 'training-kit-01' / 'tools' / 'package_training_set.py'
)
_SPEC = importlib.util.spec_from_file_location('w3tk_payload_package_training_set', _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

_DET = {'essentia_available': False}


# ---- P2-4 -------------------------------------------------------------------


def test_prompt_states_the_loaded_weights_not_stale_literals(monkeypatch) -> None:
    weights = dict(_MOD._RECO_WEIGHT_DEFAULTS)
    weights.update({'spectral_shape_fit': 0.123, 'kick_regularity_fit': 0.456, 'top_cand_fit': 0.0})
    monkeypatch.setattr(_MOD, '_load_live_reco_weights', lambda: weights)

    prompt = _MOD._build_combined_prompt(_DET, {}, None)

    assert 'spectral_shape_fit (weight 1.0)' not in prompt
    assert 'kick_regularity_fit (weight 0.5)' not in prompt
    assert 'top_cand_fit (weight 0.4)' not in prompt
    assert 'spectral_shape_fit (weight 0.123)' in prompt
    assert 'kick_regularity_fit (weight 0.456)' in prompt
    assert 'top_cand_fit (weight 0)' in prompt


# ---- P2-5 -------------------------------------------------------------------


def test_live_snapshot_carries_no_genre_tag() -> None:
    rows = [{'track_title': 'T', 'track_artist': 'A', 'bpm': 124.0,
             'bpm_confidence': 0.9, 'track_genre': 'House', 'profile': 'house',
             'is_playing': True}]

    snapshot = _MOD._build_live_corpus_snapshot(rows)

    assert snapshot and all('track_genre' not in entry for entry in snapshot)
    prompt = _MOD._build_combined_prompt(
        {**_DET, 'live_corpus_snapshot': snapshot}, {}, None)
    assert 'No library genre tag is included in this payload' in prompt
    assert '"track_genre"' not in prompt


# ---- P2-6 -------------------------------------------------------------------


def _session_rows(**constants) -> list[dict]:
    return [
        {'capture_type': 'heartbeat', 'vj_profile': 'normie',
         'effective_constants': constants},
        {'capture_type': 'heartbeat', 'vj_profile': 'normie'},
    ]


def test_session_recorded_values_replace_code_defaults() -> None:
    rows = _session_rows(
        detector={'_BPM_LOCK_RELEASE_CONFIDENCE': 0.333},
        director={'drop_trigger_threshold': 0.777},
        recommender_weights={'zcr_fit': 0.999},
    )

    prompt = _MOD._build_combined_prompt(_DET, {}, None, seq_rows=rows)

    assert '_BPM_LOCK_RELEASE_CONFIDENCE = 0.333' in prompt
    assert 'drop_trigger_threshold = 0.777' in prompt
    assert 'zcr_fit × 0.999' in prompt
    assert 'recorded by this session' in prompt


def test_code_defaults_are_labeled_as_such() -> None:
    prompt = _MOD._build_combined_prompt(_DET, {}, None, seq_rows=_session_rows())

    assert 'code defaults read at packaging time' in prompt


def test_failed_reader_is_marked_in_prompt_and_warned(monkeypatch, caplog) -> None:
    monkeypatch.setattr(_MOD, '_load_live_detector_constants', lambda: None)

    with caplog.at_level(logging.WARNING, logger='package_training_set'):
        prompt = _MOD._build_combined_prompt(_DET, {}, None, seq_rows=[])

    assert 'OFFLINE FALLBACK' in prompt
    assert any('detector' in r.getMessage() and 'fallback' in r.getMessage().lower()
               for r in caplog.records if r.levelno >= logging.WARNING)


def test_director_constants_follow_the_sessions_mood_preset() -> None:
    rows = [{'vj_profile': 'chill'}] * 5 + [{'vj_profile': 'normie'}]
    chill = _MOD._load_live_director_constants(profile='chill')
    normie = _MOD._load_live_director_constants()
    assert chill is not None and normie is not None and chill != normie

    prompt = _MOD._build_combined_prompt(_DET, {}, None, seq_rows=rows)

    assert _MOD._format_constants_line(chill) in prompt
    assert "'chill' mood preset" in prompt


# ---- live readers cover every listed key (auto-vj rc.160 sync) ---------------


def test_live_director_reader_resolves_every_listed_key() -> None:
    """The decider thresholds are set in AutoVJController.__init__, not
    _apply_profile_settings(); the stub reader used to drop them."""
    live = _MOD._load_live_director_constants()
    assert live is not None
    missing = [k for k in _MOD._DIRECTOR_CONSTANT_DEFAULTS if live.get(k) is None]
    assert missing == []
    assert live['profile_auto_reco_decider_cooldown_s'] == 20.0
    assert live['profile_auto_reco_decider_min_margin'] == live['profile_auto_reco_score_margin']


def test_live_detector_reader_resolves_every_listed_key() -> None:
    live = _MOD._load_live_detector_constants()
    assert live is not None
    missing = [k for k in _MOD._DETECTOR_CONSTANT_DEFAULTS if live.get(k) is None]
    assert missing == []
    assert live['_V3_FOLD_SUSPECT_RATIOS'] == _MOD._DETECTOR_CONSTANT_DEFAULTS['_V3_FOLD_SUSPECT_RATIOS']
    assert '_V3_FOLD_SUSPECT_RATIOS = [2.0,0.5,' in _MOD._format_constants_line(live)
