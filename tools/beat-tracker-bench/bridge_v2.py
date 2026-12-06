"""Bridge v2: churn and lock-genuineness diagnostics per tracker, per track.

Streams each pre-decoded corpus track through every requested tracker --
the project's own detector (``detector``, see ``bench_detector.py``) and
the external ones (``madmom``, ``btrack``, ``essentia``, ``beatnet``) --
and samples its BPM on a 60 Hz clock.  Per track it records:

* ``flips_per_min_raw`` -- >4% jumps between consecutive nonzero samples.
  Madmom's DBN re-estimates tempo at every registered beat, so this can
  measure per-beat jitter as much as real lane changes.
* ``flips_per_min_smoothed`` -- >4% jumps on a 2 s rolling median of the
  same stream.  If jitter collapses under smoothing the raw number was noise.
* ``lane_hops_per_min`` -- >20% jumps on the smoothed stream (octave /
  triplet-class moves): "changing its mind about the lane".
* ``first_lock_bpm``, ``bpm_at_2s``, ``bpm_at_5s``, ``time_to_move_2pct_s``
  -- how the first estimate compares with later ones, without a verdict.
* ``reference_bpm`` / ``fold`` / ``acc1`` / ``acc2`` when the corpus folder
  also holds ``bench_53_baseline.csv``.

Input (``--corpus``): a corpus folder holding ``bench_pcm/manifest.json``,
or that manifest file itself; see README.md for the format.  Output: one
JSON file (``--out``), never inside this folder unless
``--update-committed-results`` is given.

A tracker whose library is not importable in the running interpreter is
reported under ``unavailable`` and skipped; the rest of the run continues.
Each external tracker lives in its own venv, so run the driver once per
venv (see README.md).
"""
from __future__ import annotations

import argparse
import logging
import statistics as st
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bench_common as bc  # noqa: E402 -- sibling module beside this script
import bench_detector as bd  # noqa: E402

logger = logging.getLogger(__name__)

FPS = bc.FPS
SMOOTH_WINDOW_S = 2.0


def tracker_names() -> tuple[str, ...]:
    """The detector row plus every registered external-tracker adapter."""
    return ('detector', *bc.TRACKER_ADAPTERS)


def flips_per_min(bpms: list[float], duration_s: float, threshold: float = 0.04) -> float:
    """Count of >``threshold`` relative jumps between consecutive values, per minute."""
    n = sum(1 for a, b in zip(bpms, bpms[1:]) if a > 0 and abs(b - a) / a > threshold)
    return round(n / (duration_s / 60.0), 2) if duration_s > 0 else 0.0


def time_to_move(bp_all: list[tuple[float, float]], threshold: float = 0.02) -> float | None:
    """Seconds from the first nonzero estimate until it first moves more than
    ``threshold`` away from that initial value; None if it never moves.

    Separates a genuine fast lock from a tracker reporting a built-in prior
    (e.g. BTrack's 120.0) that never really engages.
    """
    if not bp_all:
        return None
    first_t, first_bpm = bp_all[0]
    if first_bpm <= 0:
        return None
    for t, b in bp_all[1:]:
        if abs(b - first_bpm) / first_bpm > threshold:
            return round(t - first_t, 2)
    return None


def smoothed_series(ticks: list[tuple[float, float]], window_s: float, fps: float) -> list[float]:
    """Rolling median over nonzero bpm ticks only (window in samples at ``fps``)."""
    window = max(1, int(round(window_s * fps)))
    buf: deque[float] = deque(maxlen=window)
    out = []
    for _, bpm in ticks:
        if bpm <= 0:
            continue
        buf.append(bpm)
        out.append(st.median(buf))
    return out


def churn_row(ticks: list[tuple[float, float]], dur: float) -> dict[str, Any]:
    """The per-track metric row shared by this driver and ``batch_311.py``."""
    bp_all = [(t, b) for t, b in ticks if b > 0]
    bp = [b for _, b in bp_all]
    tail = [b for t, b in bp_all if t >= 0.4 * dur]
    first_t, first_bpm = bp_all[0] if bp_all else (None, 0.0)
    bpm_at: dict[float, float | None] = {}
    for horizon in (2.0, 5.0):
        target = (first_t or 0.0) + horizon
        later = [b for t, b in bp_all if t >= target]
        bpm_at[horizon] = later[0] if later else None
    smoothed = smoothed_series(ticks, SMOOTH_WINDOW_S, FPS)
    return {
        'p50': round(st.median(bp), 2) if bp else 0.0,
        'p50_tail': round(st.median(tail), 2) if tail else 0.0,
        'first_lock_s': round(first_t, 2) if first_t is not None else None,
        'first_lock_bpm': round(first_bpm, 2) if bp_all else None,
        'time_to_move_2pct_s': time_to_move(bp_all, threshold=0.02),
        'bpm_at_2s': round(bpm_at[2.0], 2) if bpm_at[2.0] is not None else None,
        'bpm_at_5s': round(bpm_at[5.0], 2) if bpm_at[5.0] is not None else None,
        'flips_per_min_raw': flips_per_min(bp, dur),
        'flips_per_min_smoothed': flips_per_min(smoothed, dur),
        'lane_hops_per_min': flips_per_min(smoothed, dur, threshold=0.20),
        'n_ticks': len(bp),
        'coverage': round(len(bp) / max(1, len(ticks)), 3),
        'duration_s': round(dur, 1),
    }


def prepare_runners(names: list[str], detector: str, cfg: dict[str, Any],
                    sr: int) -> tuple[dict[str, Any], dict[str, str]]:
    """``{name: tick-producer(pcm)}`` for the usable trackers, ``{name: reason}`` for the rest."""
    runners: dict[str, Any] = {}
    unavailable: dict[str, str] = {}
    for name in names:
        if name == 'detector':
            try:
                bd.ensure_repo_on_path()
                import unicornviz.audio.analyzer  # noqa: F401 -- probe only
            except ImportError as exc:
                unavailable[name] = f'detector row unavailable here: {exc}'
                continue
            cls = bd.load_detector_module(detector).BeatTrackerV3

            def run_detector(pcm: np.ndarray, cls: Any = cls) -> list[tuple[float, float]]:
                ticks = bd.stream_onset_driven(pcm, cls(dict(cfg)), sr)
                return [(t, b) for t, b, _ in ticks]

            runners[name] = run_detector
            continue
        factory, reason = bc.probe_tracker(name, sr)
        if factory is None:
            unavailable[name] = reason or f'tracker {name} unavailable'
            continue
        runners[name] = lambda pcm, f=factory: bc.external_ticks(f(), pcm, sr)
    for name, reason in unavailable.items():
        logger.warning('%s -- skipped', reason)
    return runners, unavailable


def _attach_reference(row: dict[str, Any], ref: float | None) -> None:
    if ref is None:
        return
    fold, acc1, acc2 = bc.fold_classify(row['p50'], ref)
    row.update({'reference_bpm': ref, 'fold': fold, 'acc1': acc1, 'acc2': acc2})


def _baseline_refs(manifest: Path) -> dict[str, float]:
    """Reference BPMs from ``bench_53_baseline.csv`` beside ``bench_pcm/``, if present."""
    for folder in (manifest.parent.parent, manifest.parent):
        path = folder / bc.BASELINE_CSV_NAME
        if path.is_file():
            rows = bc.read_csv(path, ('path', 'reference_bpm'))
            return {r['path']: float(r['reference_bpm']) for r in rows if r['reference_bpm']}
    return {}


def build_parser() -> argparse.ArgumentParser:
    """Command-line options."""
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    bc.add_common_args(ap, 'corpus folder holding bench_pcm/manifest.json, or the manifest file')
    ap.add_argument('--trackers', default=','.join(tracker_names()),
                    help=f'comma list from {", ".join(tracker_names())} (default: all)')
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--sr', type=int, default=48000)
    ap.add_argument('--max-seconds', type=float, default=None)
    return ap


def main(argv: list[str] | None = None) -> int:
    """Run the bench; 0 on success, 2 on a setup error, 1 if no tracker could run."""
    args = build_parser().parse_args(argv)
    try:
        names = bc.parse_names(args.trackers, set(tracker_names()), 'tracker')
        out_path = bc.resolve_out(args.out, 'bridge_v2', args.update_committed_results)
        manifest_path = bc.find_manifest(args.corpus)
        manifest = bc.load_manifest(manifest_path)
        refs = _baseline_refs(manifest_path)
        cfg = bc.read_detector_cfg(args.detector_cfg)
        meta = bc.run_meta('bridge_v2', manifest_path, bd.detector_meta(args.detector, cfg), args)
    except (bc.BenchError, bd.DetectorUnavailable) as exc:
        logger.error('%s', exc)
        return 2
    if args.limit:
        manifest = manifest[: args.limit]

    runners, unavailable = prepare_runners(names, args.detector, cfg, args.sr)
    if not runners:
        logger.error('no tracker could run here; nothing written')
        return 1
    results: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in runners}
    t_start = time.time()
    for m in manifest:
        pcm = bc.load_pcm_npy(m['npy'])
        if args.max_seconds is not None:
            pcm = pcm[: int(args.max_seconds * bc.PCM_SAMPLE_RATE)]
        pcm = bc.resample(pcm, bc.PCM_SAMPLE_RATE, args.sr)
        dur = len(pcm) / args.sr
        for name, run in runners.items():
            row = churn_row(run(pcm), dur)
            _attach_reference(row, refs.get(m['path']))
            results[name][m['path']] = row
            logger.info('%-8s %-40s p50 %7.2f tail %7.2f lanehops/min %5.1f', name,
                        Path(m['path']).name[:40], row['p50'], row['p50_tail'],
                        row['lane_hops_per_min'])

    bc.write_json_atomic(out_path, {'meta': meta, 'results': results,
                                    'unavailable': unavailable})
    logger.info('done %d tracks x %d trackers in %.0fs -> %s', len(manifest), len(runners),
                time.time() - t_start, out_path)
    return 0


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    raise SystemExit(main())
