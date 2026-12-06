"""Shared plumbing for the beat-tracker bench drivers.

Every driver in this folder (``bridge_v2.py``, ``batch_311.py``,
``onset-prototype/run_bench.py``, ``onset-prototype/run_bench_311.py``)
uses this module for the parts that must behave the same way everywhere:

* the ``--corpus`` / ``--out`` / ``--update-committed-results`` /
  ``--detector`` / ``--detector-cfg`` options;
* the output guard: the committed September 2026 (detector rc.40) results
  live in this folder and are historical, so a driver refuses to write
  anywhere inside ``tools/beat-tracker-bench/`` unless
  ``--update-committed-results`` is given, and the default output location
  is outside the repository;
* reading the corpus files whose layout the original drivers defined
  (``bench_pcm/manifest.json``, ``bench_53_baseline.csv``,
  ``bench_reference_19lists.csv``; see this folder's README.md);
* loading external-tracker adapters so that a tracker whose library is not
  installed is reported as unavailable and the rest of the run continues;
* the Acc1/Acc2 fold ladder and the atomic JSON writer.

This module imports only the standard library and numpy, so it loads in
every adapter's own venv as well as in the project venv.
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import importlib.util
import json
import logging
import os
import shutil
import subprocess
import sys
import wave
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

logger = logging.getLogger(__name__)

BENCH_ROOT = Path(__file__).resolve().parent
REPO_ROOT = BENCH_ROOT.parent.parent
RESULTS_DIR = BENCH_ROOT / 'results'

# Default output folder: this machine's scratch area for the project, never
# inside the repository.  On a machine without /mnt/scratch the driver asks
# for --out instead of inventing a location.
DEFAULT_OUT_ROOT = Path('/mnt/scratch/unicorn-viz/beat-tracker-bench')

MANIFEST_NAME = 'manifest.json'
PCM_DIR_NAME = 'bench_pcm'
BASELINE_CSV_NAME = 'bench_53_baseline.csv'
REFERENCE_CSV_NAME = 'bench_reference_19lists.csv'
PCM_SAMPLE_RATE = 48000  # bench_pcm/*.npy are 48 kHz mono float32

BLOCK = 1024
FPS = 60.0
_EASTERN = ZoneInfo('America/New_York')

# External trackers: name -> adapter file.  Each adapter defines
# ``ExternalBeatTracker`` with ``warm_up(sr)``, ``feed(block, t0)`` and a
# ``bpm`` property, and imports its library lazily (in ``warm_up``).
TRACKER_ADAPTERS: dict[str, Path] = {
    'madmom': BENCH_ROOT / 'madmom' / 'adapter.py',
    'btrack': BENCH_ROOT / 'btrack' / 'adapter.py',
    'essentia': BENCH_ROOT / 'essentia' / 'adapter.py',
    'beatnet': BENCH_ROOT / 'beatnet' / 'adapter.py',
}

# Same fold table as drop-ins/auto-vj-01/tools/bpm_agreement_report.py's
# _FOLDS, reimplemented here per this folder's isolation rules.
_FOLDS: tuple[tuple[float, str], ...] = (
    (1.0, '1:1'),
    (2.0, '2:1'), (0.5, '1:2'),
    (3.0, '3:1'), (1.0 / 3.0, '1:3'),
    (1.5, '3:2'), (2.0 / 3.0, '2:3'),
    (4.0 / 3.0, '4:3'), (0.75, '3:4'),
    (1.25, '5:4'), (0.8, '4:5'),
)


class BenchError(Exception):
    """A user-facing setup error: bad corpus, refused output path, missing detector."""


def load_by_path(name: str, path: Path) -> ModuleType:
    """Load ``path`` as module ``name`` (this folder's dynamic-load convention)."""
    cached = sys.modules.get(name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f'cannot load a module from {path}')
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return mod


def fold_classify(detected: float, reference: float, tol: float = 0.04) -> tuple[str, bool, bool]:
    """(fold_label_or_'unrelated', acc1, acc2) for one detected/reference pair."""
    if detected <= 0.0 or reference <= 0.0:
        return 'no-data', False, False
    for ratio, label in _FOLDS:
        target = reference * ratio
        if abs(detected - target) / target <= tol:
            return label, label == '1:1', True
    return 'unrelated', False, False


# -- options ------------------------------------------------------------------

def add_common_args(ap: argparse.ArgumentParser, corpus_help: str) -> None:
    """Add the options every driver shares."""
    ap.add_argument('--corpus', required=True, type=Path, help=corpus_help)
    ap.add_argument(
        '--out', type=Path, default=None,
        help=f'output JSON file (default: a timestamped file under {DEFAULT_OUT_ROOT}/)')
    ap.add_argument(
        '--update-committed-results', action='store_true',
        help='allow --out inside tools/beat-tracker-bench/ (overwrites historical results)')
    ap.add_argument(
        '--detector', choices=('shipped', 'stock', 'e5'), default='shipped',
        help="detector under test: 'shipped' = drop-ins/auto-vj-01/beat_grid.py "
             "(default); 'stock' / 'e5' = the frozen rc.40 copies in onset-prototype/")
    ap.add_argument(
        '--detector-cfg', type=Path, default=None,
        help='JSON object passed as cfg to the detector constructor (default: {})')


def read_detector_cfg(path: Path | None) -> dict[str, Any]:
    """The ``--detector-cfg`` JSON object, or ``{}`` (what the rc.40 runs used)."""
    if path is None:
        return {}
    p = path.expanduser().resolve()
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise BenchError(f'--detector-cfg {p}: {exc}') from exc
    if not isinstance(data, dict):
        raise BenchError(f'--detector-cfg {p}: must hold a JSON object')
    return data


def resolve_out(out: Path | None, driver: str, allow_committed: bool) -> Path:
    """Resolve the output path, refusing the bench folder unless allowed."""
    if out is None:
        if not DEFAULT_OUT_ROOT.parent.is_dir():
            raise BenchError(
                f'no default output folder ({DEFAULT_OUT_ROOT.parent} does not exist); '
                'pass --out <file.json>')
        stamp = _dt.datetime.now(_EASTERN).strftime('%Y-%m-%d_%H%M%S')
        out = DEFAULT_OUT_ROOT / f'{driver}_{stamp}.json'
    resolved = out.expanduser().resolve()
    if resolved.is_relative_to(BENCH_ROOT) and not allow_committed:
        raise BenchError(
            f'refusing to write {resolved}: tools/beat-tracker-bench/ holds the committed '
            'historical (rc.40) results; write elsewhere, or pass '
            '--update-committed-results to replace them deliberately')
    if resolved.is_dir():
        raise BenchError(f'--out {resolved} is a directory; give a file name')
    return resolved


def write_json_atomic(path: Path, payload: Any) -> None:
    """Write ``payload`` beside ``path``, flush, fsync, then rename over it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.partial')
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def run_meta(driver: str, corpus: Path, detector_meta: dict[str, Any],
             args: argparse.Namespace) -> dict[str, Any]:
    """The ``meta`` block every output file starts with."""
    return {
        'driver': driver,
        'created': _dt.datetime.now(_EASTERN).isoformat(timespec='seconds'),
        'corpus': str(corpus),
        'detector': detector_meta,
        'args': {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()},
    }


# -- corpus -------------------------------------------------------------------

def _corpus_dir(corpus: Path) -> Path:
    p = corpus.expanduser().resolve()
    if not p.exists():
        raise BenchError(f'--corpus {p} does not exist')
    return p if p.is_dir() else p.parent


def find_manifest(corpus: Path) -> Path:
    """``corpus`` itself if it is a manifest file, else ``<dir>/bench_pcm/manifest.json``."""
    p = corpus.expanduser().resolve()
    if p.is_file():
        return p
    cand = _corpus_dir(p) / PCM_DIR_NAME / MANIFEST_NAME
    if not cand.is_file():
        raise BenchError(f'no {PCM_DIR_NAME}/{MANIFEST_NAME} under --corpus {p}')
    return cand


def load_manifest(manifest: Path) -> list[dict[str, Any]]:
    """Manifest entries ``{'path': str, 'npy': Path}``; npy paths stay inside its folder."""
    try:
        raw = json.loads(manifest.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise BenchError(f'{manifest}: {exc}') from exc
    if not isinstance(raw, list):
        raise BenchError(f'{manifest}: expected a JSON list of {{"path", "npy"}} objects')
    root = manifest.parent.resolve()
    out = []
    for i, m in enumerate(raw):
        if not isinstance(m, dict) or 'path' not in m or 'npy' not in m:
            raise BenchError(f'{manifest}: entry {i} needs "path" and "npy"')
        npy = Path(str(m['npy']))
        npy = (npy if npy.is_absolute() else root / npy).resolve()
        if not npy.is_relative_to(root):
            raise BenchError(f'{manifest}: entry {i} npy {npy} is outside {root}')
        out.append({'path': str(m['path']), 'npy': npy})
    return out


def load_pcm_npy(path: Path) -> np.ndarray:
    """One pre-decoded track: 48 kHz mono float32 (no pickles)."""
    return np.load(path, allow_pickle=False).astype(np.float32).reshape(-1)


def find_csv(corpus: Path, name: str) -> Path:
    """``corpus`` itself if it is a file, else ``<dir>/<name>``."""
    p = corpus.expanduser().resolve()
    if p.is_file():
        return p
    cand = _corpus_dir(p) / name
    if not cand.is_file():
        raise BenchError(f'no {name} under --corpus {p}')
    return cand


def read_csv(path: Path, required: tuple[str, ...]) -> list[dict[str, str]]:
    """Rows of ``path``; fails clearly if a required column is missing."""
    with open(path, newline='', encoding='utf-8') as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in required if c not in (reader.fieldnames or [])]
        if missing:
            raise BenchError(f'{path}: missing column(s) {", ".join(missing)}')
        return list(reader)


def reference_bpm(row: dict[str, str]) -> tuple[float, str] | None:
    """Reference ladder: owner arbitration > tag > Essentia cache; first non-empty wins."""
    for key, rung in (('owner_resolution_bpm', 'owner'), ('tag_bpm', 'tag'),
                      ('essentia_bpm', 'essentia')):
        v = (row.get(key) or '').strip()
        if v:
            return float(v), rung
    return None


def resample(pcm: np.ndarray, src: int, dst: int) -> np.ndarray:
    """Linear-interpolation resample (the bench's original approach)."""
    if src == dst:
        return pcm
    n = int(round(len(pcm) * dst / src))
    x_old = np.linspace(0.0, 1.0, len(pcm), endpoint=False)
    x_new = np.linspace(0.0, 1.0, n, endpoint=False)
    return np.interp(x_new, x_old, pcm).astype(np.float32)


def _decode_wav(path: Path, sample_rate: int,
                max_seconds: float | None) -> tuple[np.ndarray | None, str | None]:
    try:
        with wave.open(str(path), 'rb') as w:
            width, channels, rate = w.getsampwidth(), w.getnchannels(), w.getframerate()
            n = w.getnframes()
            if max_seconds is not None:
                n = min(n, int(max_seconds * rate))
            raw = w.readframes(n)
    except (OSError, wave.Error, EOFError) as exc:
        return None, f'wav: {exc}'
    if width == 2:
        data = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768.0
    elif width == 4:
        data = np.frombuffer(raw, dtype='<i4').astype(np.float32) / 2147483648.0
    else:
        return None, f'wav: unsupported sample width {width}'
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return resample(data.astype(np.float32), rate, sample_rate), None


def decode_audio(path: str, sample_rate: int,
                 max_seconds: float | None) -> tuple[np.ndarray | None, str | None]:
    """Decode to float32 mono at ``sample_rate``: ``(pcm, None)`` or ``(None, reason)``.

    16/32-bit PCM ``.wav`` files are read with the standard library; any
    other format goes through ``ffmpeg`` (argument list, no shell).
    """
    p = Path(path).expanduser()
    if p.suffix.lower() == '.wav':
        return _decode_wav(p, sample_rate, max_seconds)
    ffmpeg = shutil.which('ffmpeg')
    if ffmpeg is None:
        return None, 'ffmpeg_not_found'
    cmd = [ffmpeg, '-v', 'error', '-i', str(p)]
    if max_seconds is not None:
        cmd += ['-t', str(max_seconds)]
    cmd += ['-f', 'f32le', '-ac', '1', '-ar', str(sample_rate), '-']
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=120, check=False)
    except subprocess.TimeoutExpired:
        return None, 'timeout_120s'
    if proc.returncode != 0:
        stderr = proc.stderr.decode('utf-8', errors='replace')[:300] if proc.stderr else ''
        return None, f'exit_{proc.returncode}: {stderr}'
    if not proc.stdout:
        return None, 'empty_stdout'
    return np.frombuffer(proc.stdout, dtype=np.float32).copy(), None


# -- external trackers ----------------------------------------------------------

def parse_names(raw: str, allowed: set[str], what: str) -> list[str]:
    """Split a comma list and reject unknown names."""
    names = [n.strip() for n in raw.split(',') if n.strip()]
    bad = [n for n in names if n not in allowed]
    if bad or not names:
        raise BenchError(f'unknown {what} {bad or raw!r}; choose from {", ".join(sorted(allowed))}')
    return names


def probe_tracker(name: str, sample_rate: int) -> tuple[Callable[[], Any] | None, str | None]:
    """Return ``(factory, None)`` if the tracker works here, else ``(None, reason)``.

    Loads the adapter and runs one ``warm_up`` so a missing library shows up
    now, as ``'tracker <name> not installed: ...'``, instead of mid-run.
    """
    path = TRACKER_ADAPTERS[name]
    try:
        mod = load_by_path(f'beat_tracker_bench_adapter_{name}', path)
        cls = mod.ExternalBeatTracker
        cls().warm_up(sample_rate)
    except ImportError as exc:
        return None, f'tracker {name} not installed: {exc}'
    except Exception as exc:  # noqa: BLE001 -- any adapter failure skips only that tracker
        logger.debug('tracker %s probe failed', name, exc_info=True)
        return None, f'tracker {name} failed to start: {type(exc).__name__}: {exc}'
    return cls, None


def external_ticks(tracker: Any, pcm: np.ndarray, sample_rate: int) -> list[tuple[float, float]]:
    """Feed ``pcm`` block by block and sample ``tracker.bpm`` on a 60 Hz clock."""
    tracker.warm_up(sample_rate)
    ticks: list[tuple[float, float]] = []
    next_tick = 1.0 / FPS
    for i in range(len(pcm) // BLOCK):
        t0 = i * BLOCK / sample_rate
        tracker.feed(pcm[i * BLOCK:(i + 1) * BLOCK], t0)
        t1 = t0 + BLOCK / sample_rate
        while next_tick <= t1:
            ticks.append((next_tick, float(tracker.bpm or 0.0)))
            next_tick += 1.0 / FPS
    return ticks
