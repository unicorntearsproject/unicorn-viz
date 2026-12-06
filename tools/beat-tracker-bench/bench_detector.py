"""The project's own detector, as the bench drivers load and drive it.

``--detector`` picks which ``BeatTrackerV3`` is under test:

* ``shipped`` -- ``drop-ins/auto-vj-01/beat_grid.py``, loaded by file path
  (the same ``spec_from_file_location`` mechanism ``unicornviz/dropins.py``
  uses).  Fails clearly when the auto-vj-01 submodule is not checked out.
* ``stock`` / ``e5`` -- the frozen copies in ``onset-prototype/``.  Per
  ``results/SUMMARY.md``, ``beat_grid_stock.py`` is byte-identical to
  auto-vj-01 commit ``dd03ba3`` (detector rc.40) and ``beat_grid_e5.py`` is
  that copy plus the E5 envelope-clock patch.  They produced the committed
  tables and are kept so those tables stay reproducible.

``detector_meta()`` is what every output file records: the detector's own
``_DETECTOR_VERSION``, the class ``ENGINE_VERSION``, the auto-vj-01 commit
(read with ``git`` for ``shipped``; the documented ``dd03ba3`` for the
frozen copies), whether ``beat_grid.py`` has uncommitted edits, and the
file's SHA-256.

``stream_onset_driven()`` drives a tracker the way production does:
``Analyzer.process()`` per block, ``update()`` on a 60 Hz tick clock fed the
drained onset queue, BPM feedback into the analyzer.  The shipped detector
keeps rc.40's ``update(dt, audio, onsets=, t=, kick_regularity=)`` call, so
no adaptation is needed.  ``unicornviz`` is imported only when a detector
row actually runs, so this module also loads inside an adapter's venv.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np

BENCH_ROOT = Path(__file__).resolve().parent
REPO_ROOT = BENCH_ROOT.parent.parent
AUTO_VJ_DIR = REPO_ROOT / 'drop-ins' / 'auto-vj-01'

DETECTOR_FILES: dict[str, Path] = {
    'shipped': AUTO_VJ_DIR / 'beat_grid.py',
    'stock': BENCH_ROOT / 'onset-prototype' / 'beat_grid_stock.py',
    'e5': BENCH_ROOT / 'onset-prototype' / 'beat_grid_e5.py',
}
# Source commit of the frozen copies, from results/SUMMARY.md's header.
_FROZEN_SOURCE = {
    'stock': ('dd03ba3', 'frozen copy, byte-identical to auto-vj-01 dd03ba3'),
    'e5': ('dd03ba3', 'frozen copy of auto-vj-01 dd03ba3 plus the E5 patch'),
}

BLOCK = 1024
FPS = 60.0


class DetectorUnavailable(Exception):
    """The requested detector file cannot be found or loaded."""


def load_detector_module(choice: str):  # noqa: ANN201 -- a module object
    """Load the chosen ``beat_grid`` module by file path (cached per choice)."""
    path = DETECTOR_FILES[choice]
    if not path.is_file():
        if choice == 'shipped':
            raise DetectorUnavailable(
                f'shipped detector not found at {path}: the drop-ins/auto-vj-01 '
                'submodule is not checked out (git submodule update --init '
                "drop-ins/auto-vj-01), or use --detector stock / e5")
        raise DetectorUnavailable(f'frozen detector copy missing: {path}')
    name = f'beat_tracker_bench_detector_{choice}'
    cached = sys.modules.get(name)
    if cached is not None:
        return cached
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise DetectorUnavailable(f'cannot load {path}')
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:
        sys.modules.pop(name, None)
        raise DetectorUnavailable(f'{path} failed to import: {exc}') from exc
    if not hasattr(mod, 'BeatTrackerV3'):
        raise DetectorUnavailable(f'{path} has no BeatTrackerV3')
    return mod


def _git(args: list[str]) -> str | None:
    """Run one read-only git command in the auto-vj-01 checkout; None on failure."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    try:
        proc = subprocess.run(['git', '-C', str(AUTO_VJ_DIR), *args], capture_output=True,
                              text=True, timeout=30, check=False, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def detector_meta(choice: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """Provenance of the detector under test, recorded in every output file."""
    mod = load_detector_module(choice)
    path = DETECTOR_FILES[choice]
    meta: dict[str, Any] = {
        'choice': choice,
        'file': str(path),
        'file_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'detector_version': getattr(mod, '_DETECTOR_VERSION', None),
        'engine_version': getattr(mod.BeatTrackerV3, 'ENGINE_VERSION', None),
        'cfg': cfg,
    }
    if choice == 'shipped':
        meta['auto_vj_01_commit'] = _git(['rev-parse', 'HEAD'])
        status = _git(['status', '--porcelain', '--', 'beat_grid.py'])
        meta['beat_grid_uncommitted_edits'] = None if status is None else bool(status)
    else:
        meta['auto_vj_01_commit'], meta['source'] = _FROZEN_SOURCE[choice]
    return meta


def kick_regularity_state():  # noqa: ANN201
    """Fresh 16-deep kick-band-energy deque + its regularity() reader.

    Mirrors ``AutoVJController._compute_kick_regularity()``: kick-band
    energy (bands 0:12, ~31-99 Hz) sampled on onset ticks, regularity =
    1 - std/mean, read one tick stale.
    """
    energies: deque[float] = deque(maxlen=16)

    def regularity() -> float:
        if len(energies) < 4:
            return 0.0
        ke = np.array(energies, dtype=np.float32)
        m = float(ke.mean())
        if m < 1e-6:
            return 0.0
        return float(1.0 - min(1.0, ke.std() / m))

    return energies, regularity


def feedback_confidence(tracker: Any) -> float:
    """Confidence for ``Analyzer.set_expected_bpm()``, zeroed under the live T4 guard."""
    if bool(getattr(tracker, 'candidate_lock_disagreement', False)):
        return 0.0
    return float(tracker.confidence)


def stream_onset_driven(pcm: np.ndarray, tracker: Any,
                        sample_rate: int) -> list[tuple[float, float, float]]:
    """Production-faithful replay; returns ``(t, bpm, confidence)`` per 60 Hz tick."""
    from unicornviz.audio.analyzer import Analyzer

    analyzer = Analyzer()
    analyzer.set_sample_rate(sample_rate)
    kick_energies, kick_regularity = kick_regularity_state()
    ticks: list[tuple[float, float, float]] = []
    tick_dt = 1.0 / FPS
    next_tick = tick_dt
    for i in range(len(pcm) // BLOCK):
        t0 = i * BLOCK / sample_rate
        audio = analyzer.process(pcm[i * BLOCK:(i + 1) * BLOCK], t=t0)
        t1 = t0 + BLOCK / sample_rate
        while next_tick <= t1:
            onsets = analyzer.drain_onsets()
            tracker.update(tick_dt, audio, onsets=onsets, t=next_tick,
                           kick_regularity=kick_regularity())
            if onsets:
                bands = audio.bands
                if isinstance(bands, np.ndarray) and len(bands) >= 12:
                    kick_energies.append(float(bands[0:12].mean()))
            if tracker.bpm > 0:
                analyzer.set_expected_bpm(tracker.bpm, feedback_confidence(tracker))
            ticks.append((next_tick, float(tracker.bpm), float(tracker.confidence)))
            next_tick += tick_dt
    return ticks


def ensure_repo_on_path() -> None:
    """Make ``unicornviz`` importable when a driver runs from any directory."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
