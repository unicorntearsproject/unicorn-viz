"""Regression tests for tools audit 2026-11-25 generator and bench findings.

- B-P2-6: the spectral-fingerprint generator and its committed output no
  longer match ``unicornviz/audio/profiles.py``; both must say so.
- B-P2-7: ``gen_fireworks`` left two particles uninitialized (``np.empty``).
- B-P2-8: the beat-tracker bench drivers read a corpus that is gone; they
  must say so and stop before reading or writing anything.
- B-P2-9: the bench summary must name the detector version it describes.

Generators run with their output folder pointed at ``tmp_path``.
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

_REPO = Path(__file__).resolve().parents[1]
_TOOLS = _REPO / 'tools'
_BENCH = _TOOLS / 'beat-tracker-bench'
_DRIVERS = [
    ('bridge_v2.py', ['madmom']),
    ('batch_311.py', ['madmom']),
    ('onset-prototype/run_bench.py', []),
    ('onset-prototype/run_bench_311.py', []),
]


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# -- B-P2-6 -----------------------------------------------------------------

def test_fingerprint_tools_are_marked_historical() -> None:
    for name in ('gen_spectral_fingerprints.py', 'spectral_fingerprints_out.py'):
        head = (_TOOLS / name).read_text(encoding='utf-8')[:1500]
        assert 'HISTORICAL' in head, name
        assert 'unicornviz/audio/profiles.py' in head, name


def test_the_live_table_really_has_drifted_from_the_tool_output() -> None:
    """If this starts failing the table was re-synced: revisit the notices."""
    from unicornviz.audio.profiles import PROFILES

    out = _load(_TOOLS / 'spectral_fingerprints_out.py', 'w3_fp_out')
    live = {k: list(p.expected_bands) for k, p in PROFILES.items()
            if getattr(p, 'expected_bands', None)}
    same = [k for k, v in live.items()
            if k in out.EXPECTED_BANDS and list(out.EXPECTED_BANDS[k]) == v]
    assert len(same) < len(live) // 2


# -- B-P2-7 -----------------------------------------------------------------

def test_fireworks_has_no_uninitialized_particles(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # the module creates its scene folder on import
    mod = _load(_TOOLS / 'gen_sim_scenes.py', 'w3_gen_sim_scenes')
    monkeypatch.setattr(mod, 'SCENES', tmp_path)
    real_empty = np.empty

    def poisoned_empty(shape, dtype=float, *args, **kwargs):  # type: ignore[no-untyped-def]
        arr = real_empty(shape, dtype, *args, **kwargs)
        arr.fill(np.nan)  # what "whatever was in memory" can be
        return arr

    monkeypatch.setattr(mod.np, 'empty', poisoned_empty)
    mod.gen_fireworks()
    text = (tmp_path / 'fireworks_burst.usda').read_text()
    assert 'nan' not in text.lower()


# -- B-P2-8 -----------------------------------------------------------------

@pytest.mark.parametrize(('rel', 'args'), _DRIVERS)
def test_dead_bench_driver_is_marked_and_stops(rel: str, args: list[str]) -> None:
    path = _BENCH / rel
    source = path.read_text(encoding='utf-8')
    assert source.startswith('"""NON-FUNCTIONAL'), rel
    block = re.search(r"SCRATCH = Path\(([^)]*)\)", (_BENCH / 'bridge_v2.py').read_text())
    assert block
    scratch = ''.join(re.findall(r"'([^']*)'", block.group(1)))
    assert Path(scratch).is_absolute() and scratch.endswith('/scratchpad')
    if Path(scratch).exists():
        pytest.skip('the old bench corpus path exists on this machine')
    results = sorted(p for p in _BENCH.rglob('*') if p.suffix in ('.json', '.csv'))
    before = {p: p.stat().st_mtime_ns for p in results}

    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    proc = subprocess.run([sys.executable, str(path), *args], capture_output=True,
                          text=True, timeout=120, check=False, env=env,
                          cwd=path.parent)
    assert proc.returncode == 2, proc.stderr[-2000:]
    assert 'NON-FUNCTIONAL' in proc.stderr
    assert {p: p.stat().st_mtime_ns for p in results} == before

    helped = subprocess.run([sys.executable, str(path), '--help'], capture_output=True,
                            text=True, timeout=120, check=False, env=env,
                            cwd=path.parent)
    assert 'NON-FUNCTIONAL' in helped.stdout


# -- B-P2-9 -----------------------------------------------------------------

def test_bench_summary_names_the_frozen_detector_version() -> None:
    stock = (_BENCH / 'onset-prototype' / 'beat_grid_stock.py').read_text(encoding='utf-8')
    version = re.search(r"^_DETECTOR_VERSION = '1\.0\.0-(rc\.\d+)'", stock, re.M)
    assert version
    summary = (_BENCH / 'results' / 'SUMMARY.md').read_text(encoding='utf-8')
    stamp = summary[:1500]
    assert version.group(1) in stamp
    assert 'not the shipped' in stamp
