"""Regression tests for tools audit 2026-11-25 Part B P3 fixes.

B-P3-9: ``tools/profiling/ft_ab/make_config.py`` had no argument parser and
ran ``main()`` at import, so ``-h`` became the output folder and created
``./-h/config.toml``.  ``--help`` must print the docstring and write nothing.
B-P3-14: ``tools/audit_pingpong_friends.py`` put its docstring after
``from __future__``, so ``__doc__`` was None and ``--help`` had no
description.

Also covers existing behavior of the bench's ``ComplexOnsetDetector`` after
its dead ``_normalize`` method (B-P3-7) was removed.

The scripts run as subprocesses with ``cwd`` set to pytest's tmp dir, so a
regression writes only there.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import numpy as np

_REPO = Path(__file__).resolve().parents[1]
_MAKE_CONFIG = _REPO / 'tools' / 'profiling' / 'ft_ab' / 'make_config.py'
_PINGPONG = _REPO / 'tools' / 'audit_pingpong_friends.py'
_ONSET_DIR = _REPO / 'tools' / 'beat-tracker-bench' / 'onset-prototype'


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env['AB_OWNER_ROOT'] = str(cwd / 'no-owner')
    return subprocess.run([sys.executable, *args], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=120, check=False)


def test_make_config_short_help_prints_usage_and_writes_nothing(tmp_path: Path) -> None:
    proc = _run([str(_MAKE_CONFIG), '-h'], tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert 'A/B run config' in proc.stdout
    assert not (tmp_path / '-h').exists()


def test_make_config_long_help_ignores_ab_dir(tmp_path: Path) -> None:
    ab = tmp_path / 'ab'
    proc = _run([str(_MAKE_CONFIG), '--help', str(ab)], tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert 'A/B run config' in proc.stdout
    assert not ab.exists()


def test_pingpong_audit_help_has_description(tmp_path: Path) -> None:
    proc = _run([str(_PINGPONG), '--help'], tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert 'Audit ping-pong friend registrations' in proc.stdout


def _load_complex_onset() -> ModuleType:
    sys.path.insert(0, str(_ONSET_DIR))
    try:
        spec = importlib.util.spec_from_file_location(
            'p3tools_complex_onset', _ONSET_DIR / 'complex_onset.py')
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(str(_ONSET_DIR))


def test_complex_onset_emits_100hz_nonnegative_ticks() -> None:
    mod = _load_complex_onset()
    det = mod.ComplexOnsetDetector()
    sr = 48000
    det.warm_up(sr)
    rng = np.random.default_rng(1234)
    pcm = rng.standard_normal(sr).astype(np.float32) * 0.1
    ticks = []
    for start in range(0, sr, 1024):
        ticks += det.feed(pcm[start:start + 1024])
    assert len(ticks) == 100
    times = [t for t, _ in ticks]
    assert times == sorted(times)
    assert abs(times[0] - 0.01) < 1e-9
    assert all(z >= 0.0 for _, z in ticks)
