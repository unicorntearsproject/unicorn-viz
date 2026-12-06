"""Regression tests for train -> promote: audit 2026-11-25 P2-9.

The fit is keyed by audio-feature columns (bpm, rms, ...) while the runtime
loader in auto-vj-01 reads only recommender term names (zcr_fit, ...), so a
promotion changed nothing yet printed "Promoted".  A one-row fit and a NaN
fit both succeeded, and the NaN file was promoted.  Synthetic data only.
"""
from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

_KIT = Path(__file__).resolve().parents[1] / 'drop-ins' / 'training-kit-01' / 'tools'


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # frozen slotted dataclasses look themselves up
    spec.loader.exec_module(mod)
    return mod


_PROMOTE = _load('w3tk_promote_weights', _KIT / 'promote_weights.py')
_LIB = _load('w3tk_training_lib', _KIT / 'training' / 'training_lib.py')


def _fitted(tmp_path: Path, weights: dict) -> Path:
    path = tmp_path / 'fitted.json'
    path.write_text(json.dumps({'weights': weights}), encoding='utf-8')
    return path


# ---- promote_weights.py --------------------------------------------------------


def test_feature_keyed_fit_is_refused(tmp_path: Path, capsys) -> None:
    """What train_weights.py writes: audio-feature coefficients, none of which
    the runtime reads."""
    weights_dir = tmp_path / 'weights'
    fitted = _fitted(tmp_path, {'bpm': 0.3, 'rms': -0.1})

    assert _PROMOTE.main([str(fitted), '--weights-dir', str(weights_dir)]) == 1

    assert not (weights_dir / 'recommender-weights.json').exists()
    assert 'bpm' in capsys.readouterr().err


def test_any_unknown_key_is_refused(tmp_path: Path) -> None:
    weights_dir = tmp_path / 'weights'
    fitted = _fitted(tmp_path, {'zcr_fit': 0.3, 'zcr_fitt': 0.2})

    assert _PROMOTE.main([str(fitted), '--weights-dir', str(weights_dir)]) == 1
    assert not weights_dir.exists()


def test_non_finite_weight_is_refused(tmp_path: Path) -> None:
    fitted = tmp_path / 'fitted.json'
    fitted.write_text('{"weights": {"zcr_fit": NaN}}', encoding='utf-8')

    with pytest.raises(ValueError, match='finite'):
        _PROMOTE._load_and_validate(fitted)
    assert _PROMOTE.main([str(fitted), '--weights-dir', str(tmp_path / 'w')]) == 1


def test_recommender_term_weights_still_promote(tmp_path: Path) -> None:
    weights_dir = tmp_path / 'weights'
    fitted = _fitted(tmp_path, {'zcr_fit': 0.3, 'onset_fit': 0.7})

    assert _PROMOTE.main([str(fitted), '--weights-dir', str(weights_dir)]) == 0
    payload = json.loads((weights_dir / 'recommender-weights.json').read_text(encoding='utf-8'))
    assert payload['weights'] == {'zcr_fit': 0.3, 'onset_fit': 0.7}


# ---- training_lib.fit_ridge_weights ------------------------------------------


def _rows(n: int) -> list[dict]:
    return [{'bpm': 100.0 + 5 * i, 'target_score': 0.1 * i} for i in range(n)]


def test_one_row_fit_is_refused() -> None:
    with pytest.raises(ValueError, match='rows'):
        _LIB.fit_ridge_weights(_rows(1), 'target_score', ['bpm'], 1.0)


def test_nan_target_rows_are_skipped_not_fitted() -> None:
    rows = _rows(4) + [{'bpm': 130.0, 'target_score': float('nan')}]

    fit = _LIB.fit_ridge_weights(rows, 'target_score', ['bpm'], 1.0)

    assert fit.metrics['row_count'] == 4
    assert math.isfinite(fit.bias)
    assert all(math.isfinite(v) for v in fit.weights.values())


def test_nan_feature_rows_are_skipped_not_fitted() -> None:
    rows = _rows(4) + [{'bpm': float('nan'), 'target_score': 0.5}]

    fit = _LIB.fit_ridge_weights(rows, 'target_score', ['bpm'], 1.0)

    assert fit.metrics['row_count'] == 4
    assert all(math.isfinite(v) for v in fit.weights.values())
