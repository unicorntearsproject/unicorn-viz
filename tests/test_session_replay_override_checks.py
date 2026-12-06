"""Regression tests: replay overrides that did nothing, and an unseeded RNG.

Audit 2026-11-25 (training-kit):

- **P2-7.**  ``session_replay.py --override`` accepted any key.  Typos and
  module constants were silently ignored, and per-mood director keys
  (``build_min_hold_s``, ``drop_cooldown_s``, ``phrase_bias_max`` ...) were
  ignored too because the replay runs in auto mood, which reads the clean
  presets, not config.  Now an unknown key is refused with the nearest
  valid names, a per-mood key in auto mood is refused with what to pass
  instead, and every accepted override is checked against the live
  controller (or beat grid) and recorded in the summary.
- **P2-8.**  ``--seed`` did not seed the controller's own RNG, so two runs
  with one seed picked different effects.  The seed now reaches the
  controller and is recorded in the summary.

Sessions are tiny synthetic clips in pytest tmp dirs.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest
import scipy.io.wavfile as wavfile

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO))

_TOOLS = _REPO / 'drop-ins' / 'training-kit-01' / 'tools'


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


session_replay = _load('test_replay_override_checks_session_replay',
                       _TOOLS / 'session_replay.py')
_GEN = _load('test_replay_override_checks_gen', _TOOLS / 'gen_bpm_eval_corpus.py')


@pytest.fixture(scope='module')
def clips(tmp_path_factory) -> list[Path]:
    tmp = tmp_path_factory.mktemp('replay_override_clips')
    files = []
    for bpm, stem in ((124.0, 'clip_a'), (128.0, 'clip_b')):
        pcm, _truth = _GEN.generate_clip(bpm, duration_s=15.0, seed=3)
        path = tmp / f'{stem}.wav'
        wavfile.write(str(path), _GEN.SR, (pcm * 32767).astype(np.int16))
        files.append(path)
    return files


def _run(clips: list[Path], out_dir: Path, *, seed: int | None = 11,
         extra_cfg: dict | None = None) -> dict:
    return session_replay.run_session(
        clips, max_duration_s=15.0, gap_s=1.0, crossfade_s=0.0,
        out_dir=out_dir, seed=seed,
        extra_cfg={'startup_grace_s': 2.0, **(extra_cfg or {})})


def _effect_names(out_dir: Path) -> list[str]:
    seq_files = sorted(out_dir.glob('sequence-replay-*.jsonl'))
    assert seq_files
    rows = [json.loads(line) for line in
            seq_files[0].read_text(encoding='utf-8').splitlines()]
    return [str(r.get('effect_name', '')) for r in rows]


# ── P2-7: unknown keys ────────────────────────────────────────────────────


@pytest.mark.parametrize(('typo', 'suggestion'), [
    ('drop_triger_threshold', 'drop_trigger_threshold'),
    ('phrase_tolerance', 'phase_tolerance'),
])
def test_typo_is_rejected_with_the_nearest_names(
        clips: list[Path], tmp_path: Path, typo: str, suggestion: str) -> None:
    with pytest.raises(session_replay.OverrideError) as exc:
        _run(clips, tmp_path / 'out', extra_cfg={typo: 0.99})
    assert typo in str(exc.value)
    assert suggestion in str(exc.value)


def test_module_constant_is_not_a_config_key(clips: list[Path], tmp_path: Path) -> None:
    with pytest.raises(session_replay.OverrideError, match='_V2_DWELL_BARS'):
        _run(clips, tmp_path / 'out', extra_cfg={'_V2_DWELL_BARS': 1})


def test_cli_reports_a_rejected_override_and_exits_nonzero(
        clips: list[Path], tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(session_replay, '_run_packager', lambda *a, **k: 0)
    rc = session_replay.main([
        '--tracks', str(clips[0]), '--out-dir', str(tmp_path / 'out'),
        '--max-duration', '2', '--override', 'drop_triger_threshold=0.99',
    ])
    assert rc == 2
    assert 'drop_trigger_threshold' in capsys.readouterr().err


# ── P2-7: per-mood keys ───────────────────────────────────────────────────


def test_mood_key_in_auto_mood_is_refused_with_what_to_pass(
        clips: list[Path], tmp_path: Path) -> None:
    with pytest.raises(session_replay.OverrideError) as exc:
        _run(clips, tmp_path / 'out', extra_cfg={'build_min_hold_s': 30.0})
    msg = str(exc.value)
    assert 'build_min_hold_s' in msg
    assert 'auto_profile_enabled=false' in msg


def test_value_the_reader_discards_is_refused(clips: list[Path], tmp_path: Path) -> None:
    """``phrase_bias_max = 0`` reads as unset (``or 0.15``): say so."""
    with pytest.raises(session_replay.OverrideError) as exc:
        _run(clips, tmp_path / 'out',
             extra_cfg={'auto_profile_enabled': False, 'phrase_bias_max': 0.0})
    assert 'phrase_bias_max' in str(exc.value)
    assert '0.15' in str(exc.value)


def test_director_overrides_take_effect_and_are_recorded(
        clips: list[Path], tmp_path: Path) -> None:
    overrides = {
        'auto_profile_enabled': False,
        'build_min_hold_s': 30.0,
        'drop_trigger_threshold': 0.99,
        'drop_cooldown_s': 600.0,
        'phrase_bias_max': 0.5,
        'tempo_hold_s': 30.0,
        'phase_tolerance': 0.3,
    }
    # Normie's values: what these keys resolve to without the override
    # (phrase_bias_max has no preset value; 0.15 is its code literal).
    normie = {'build_min_hold_s': 3.0, 'drop_trigger_threshold': 0.65,
              'drop_cooldown_s': 30.0, 'phrase_bias_max': 0.15}
    summary = _run(clips, tmp_path / 'probe', extra_cfg=overrides)

    recorded = summary['overrides']
    assert set(recorded) == {'startup_grace_s', *overrides}
    for key, value in overrides.items():
        assert recorded[key]['effective'] == pytest.approx(value), key
        assert recorded[key]['source'] != 'config', key
    for key, default in normie.items():
        assert recorded[key]['scope'] == 'mood'
        assert recorded[key]['effective'] != pytest.approx(default), key
    assert recorded['tempo_hold_s']['source'] == 'grid._tempo_hold_s'
    assert recorded['phase_tolerance']['source'] == 'grid._phase_tol'
    assert summary['override_problems'] == []

    sidecar = sorted((tmp_path / 'probe').glob('replay-run-*.json'))
    assert sidecar
    stored = json.loads(sidecar[0].read_text(encoding='utf-8'))
    assert stored['overrides']['drop_cooldown_s']['effective'] == pytest.approx(600.0)


# ── P2-8: seed ───────────────────────────────────────────────────────────


def test_same_seed_same_picks_different_seed_differs(
        clips: list[Path], tmp_path: Path) -> None:
    runs = {}
    # 5 and 2 pick differently on these clips (5 and 6 happen to agree: a
    # 30 s session makes only two or three picks).
    for label, seed in (('a', 5), ('b', 5), ('c', 2)):
        summary = _run(clips, tmp_path / label, seed=seed)
        assert summary['seed'] == seed
        runs[label] = _effect_names(tmp_path / label)
    assert runs['a'] == runs['b']
    assert runs['a'] != runs['c']
