"""Driver + scorer for the onset-prototype bench (auto-vj-v3 roadmap Part 0,
Program B): `BeatTrackerV3` rows on the same pre-decoded corpus, holding
everything fixed except which detector / onset path feeds the tracker.

  detector  -- the detector under test (``--detector``: ``shipped`` =
               drop-ins/auto-vj-01/beat_grid.py, the default; ``stock`` /
               ``e5`` = the frozen rc.40 copies beside this file), driven
               by this project's own production onset detector
               (`unicornviz/audio/analyzer.py`'s `Analyzer`) exactly as
               production drives it.  The September 2026 "stock" and "e5"
               rows are ``--detector stock`` and ``--detector e5``.
  odf       -- prototype row: the frozen E5-patched `BeatTrackerV3`,
               subclassed by `v3_odf_tracker.build_odf_tracker_class()` to
               bypass the onset-event path and write the envelope ring
               directly from `complex_onset.ComplexOnsetDetector`'s 100 Hz
               ODF stream.  Always the frozen e5 class: the subclass patches
               rc.40 internals.  The shipped detector's own equivalent is
               ``env_source = 'dense_complex'`` (pass it with
               ``--detector-cfg``).
  stock-odf -- prototype control: the same direct-write path as ``odf``,
               fed by this project's own spectral-flux onset value
               (`stock_flux_odf.StockFluxOnsetSource`).  Isolates whether
               ``odf``'s gain comes from the onset function or from
               bypassing the discrete pulse-placement path.

No `_V2_*`/`_V3_*` tunable is touched in any row.  Every output records
which detector file, ``_DETECTOR_VERSION`` and auto-vj-01 commit each row
ran (``meta.rows``).

Input (``--corpus``): a corpus folder holding ``bench_pcm/manifest.json``
(48 kHz mono float32 ``.npy`` per track) and ``bench_53_baseline.csv``
(``path``, ``reference_bpm``, ``note``); see ../README.md.  Only tracks
listed in both are scored.  Output: one JSON file (``--out``), never
inside tools/beat-tracker-bench/ unless ``--update-committed-results``.

Run with the project venv (needs numpy and this repo's `unicornviz`)::

    .venv/bin/python tools/beat-tracker-bench/onset-prototype/run_bench.py \\
        --corpus <dir> [--out <file.json>] [--rows detector,odf,stock-odf]
"""
from __future__ import annotations

import argparse
import functools
import logging
import statistics as st
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

HERE = Path(__file__).resolve().parent
BENCH_ROOT = HERE.parent
for _p in (BENCH_ROOT, HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import bench_common as bc  # noqa: E402 -- bench modules, by folder
import bench_detector as bd  # noqa: E402
import bridge_v2 as bv2  # noqa: E402

bd.ensure_repo_on_path()

from unicornviz.audio.analyzer import Analyzer  # noqa: E402

logger = logging.getLogger(__name__)

complex_onset = bc.load_by_path('_onset_proto_complex_onset', HERE / 'complex_onset.py')
stock_flux_odf = bc.load_by_path('_onset_proto_stock_flux_odf', HERE / 'stock_flux_odf.py')
odf_tracker_mod = bc.load_by_path('_onset_proto_odf_tracker', HERE / 'v3_odf_tracker.py')

BLOCK = bc.BLOCK
FPS = bc.FPS
SAMPLE_RATE = bc.PCM_SAMPLE_RATE  # this bench's standard rate -- see complex_onset.py's
# module docstring for why 48000 specifically (matches track_replay.py's
# TARGET_SR and the rest of this bench).

ROWS = ('detector', 'odf', 'stock-odf')
ODF_DETECTOR = 'e5'  # the frozen class the prototype ODF rows subclass

fold_classify = bc.fold_classify


@functools.cache
def odf_tracker_cls() -> type:
    """The ODF-driven subclass of the frozen e5 `BeatTrackerV3` (built once)."""
    e5 = bd.load_detector_module(ODF_DETECTOR)
    return odf_tracker_mod.build_odf_tracker_class(e5.BeatTrackerV3)


def stream_onset_driven(pcm: np.ndarray, tracker: Any) -> list[tuple[float, float, float]]:
    """``detector`` row: production-faithful replay via Analyzer's own onset detector."""
    return bd.stream_onset_driven(pcm, tracker, SAMPLE_RATE)


def _stream_direct_write(
    pcm: np.ndarray, tracker, odf_ticks: list[tuple[float, float]],
) -> list[tuple[float, float, float]]:
    """Shared second half of rows 3/4: drive `tracker` from a precomputed
    `(t, odf_z)` stream via the direct-write path.

    Analyzer still runs normally (bands/energy features `update()` needs,
    and its own onset detector for `kick_regularity` sampling only — held
    identical to rows 1/2 so the only thing that changes between rows is
    which stream produced `odf_ticks`). `tracker.update()` is always
    called with ``onsets=None`` so the base class's onset-event path
    never fires; see `v3_odf_tracker.py`'s module docstring for how the
    bypass works.
    """
    analyzer = Analyzer()
    analyzer.set_sample_rate(SAMPLE_RATE)
    kick_energies, kick_regularity = bd.kick_regularity_state()

    if odf_ticks:
        times = np.fromiter((t for t, _ in odf_ticks), dtype=np.float64, count=len(odf_ticks))
        values = np.fromiter((v for _, v in odf_ticks), dtype=np.float64, count=len(odf_ticks))
    else:
        times = np.zeros(0, dtype=np.float64)
        values = np.zeros(0, dtype=np.float64)
    tracker.set_odf_stream(times, values)

    ticks: list[tuple[float, float, float]] = []
    tick_dt = 1.0 / FPS
    next_tick = tick_dt
    n_blocks = len(pcm) // BLOCK
    for i in range(n_blocks):
        block = pcm[i * BLOCK:(i + 1) * BLOCK]
        t0 = i * BLOCK / SAMPLE_RATE
        audio = analyzer.process(block, t=t0)
        t1 = t0 + BLOCK / SAMPLE_RATE
        while next_tick <= t1:
            onsets = analyzer.drain_onsets()  # kick_regularity timing only; discarded otherwise
            kr = kick_regularity()
            tracker.update(tick_dt, audio, onsets=None, t=next_tick, kick_regularity=kr)
            if onsets:
                bands = audio.bands
                if isinstance(bands, np.ndarray) and len(bands) >= 12:
                    kick_energies.append(float(bands[0:12].mean()))
            if tracker.bpm > 0:
                analyzer.set_expected_bpm(tracker.bpm, bd.feedback_confidence(tracker))
            ticks.append((next_tick, float(tracker.bpm), float(tracker.confidence)))
            next_tick += tick_dt
    return ticks


def stream_odf_driven(pcm: np.ndarray, tracker) -> list[tuple[float, float, float]]:
    """Row 3: envelope ring written directly from the complex-domain ODF.

    `ComplexOnsetDetector` runs over the whole track to build its
    `(t, odf_z)` stream up front — a driver-loop convenience; the detector
    itself is still strictly causal per its own docstring. See
    `_stream_direct_write()` for the shared driving loop.
    """
    detector = complex_onset.ComplexOnsetDetector()
    detector.warm_up(SAMPLE_RATE)
    odf_ticks: list[tuple[float, float]] = []
    n_blocks = len(pcm) // BLOCK
    for i in range(n_blocks):
        block = pcm[i * BLOCK:(i + 1) * BLOCK]
        odf_ticks.extend(detector.feed(block, i * BLOCK / SAMPLE_RATE))
    return _stream_direct_write(pcm, tracker, odf_ticks)


def stream_stock_odf_driven(pcm: np.ndarray, tracker) -> list[tuple[float, float, float]]:
    """Row 4 (control): envelope ring written directly from this project's
    OWN spectral-flux onset value (not the complex-domain one), through
    the exact same direct-write path row 3 uses. See `stock_flux_odf.py`'s
    module docstring for why this control exists.

    Runs its own throwaway `Analyzer` instance to extract `spectral_flux`
    per block (a second full pass over the PCM, separate from the "real"
    Analyzer `_stream_direct_write()` drives) — mirrors row 3's own two-
    pass shape (one pass to build the ODF stream, one to drive the
    tracker), so both rows have the same structure and only the ODF
    source differs.
    """
    flux_analyzer = Analyzer()
    flux_analyzer.set_sample_rate(SAMPLE_RATE)
    flux_source = stock_flux_odf.StockFluxOnsetSource()
    flux_source.warm_up(SAMPLE_RATE)
    odf_ticks: list[tuple[float, float]] = []
    n_blocks = len(pcm) // BLOCK
    for i in range(n_blocks):
        block = pcm[i * BLOCK:(i + 1) * BLOCK]
        t0 = i * BLOCK / SAMPLE_RATE
        audio = flux_analyzer.process(block, t=t0)
        t1 = t0 + BLOCK / SAMPLE_RATE
        odf_ticks.extend(flux_source.feed_flux(audio.spectral_flux, t0, t1))
    return _stream_direct_write(pcm, tracker, odf_ticks)


def score_track(ticks: list[tuple[float, float, float]], ref_bpm: float, dur: float) -> dict:
    """One track's row: bridge_v2's churn/lock-latency metrics + Acc1/Acc2."""
    bp_all = [(t, b) for t, b, _ in ticks]
    bp = [b for _, b in bp_all if b > 0]
    tail = [b for t, b in bp_all if b > 0 and t >= 0.4 * dur]
    p50 = float(st.median(bp)) if bp else 0.0
    p50_tail = float(st.median(tail)) if tail else 0.0
    fold, acc1, acc2 = fold_classify(p50, ref_bpm)
    fold_tail, acc1_tail, acc2_tail = fold_classify(p50_tail, ref_bpm)
    smoothed = bv2.smoothed_series([(t, b) for t, b, _ in ticks], bv2.SMOOTH_WINDOW_S, FPS)
    nonzero_bp = [(t, b) for t, b, _ in ticks if b > 0]
    return {
        'p50': round(p50, 2),
        'p50_tail': round(p50_tail, 2),
        'reference_bpm': ref_bpm,
        'fold': fold, 'acc1': acc1, 'acc2': acc2,
        'fold_tail': fold_tail, 'acc1_tail': acc1_tail, 'acc2_tail': acc2_tail,
        'bpm_error_pct': round(abs(p50 - ref_bpm) / ref_bpm * 100.0, 2) if ref_bpm > 0 else -1.0,
        'time_to_move_2pct_s': bv2.time_to_move(nonzero_bp, threshold=0.02),
        'flips_per_min_raw': bv2.flips_per_min(bp, dur),
        'flips_per_min_smoothed': bv2.flips_per_min(smoothed, dur),
        'lane_hops_per_min': bv2.flips_per_min(smoothed, dur, threshold=0.20),
        'n_ticks': len(bp),
        'coverage': round(len(bp) / max(1, len(ticks)), 3),
        'duration_s': round(dur, 1),
    }


def row_detector(row: str, detector: str) -> str:
    """Which detector file a row runs: ``--detector`` for 'detector', frozen e5 otherwise."""
    return detector if row == 'detector' else ODF_DETECTOR


def build_tracker(row: str, detector: str, cfg: dict[str, Any]) -> Any:
    """A fresh tracker for ``row``."""
    if row == 'detector':
        return bd.load_detector_module(detector).BeatTrackerV3(dict(cfg))
    if row in ('odf', 'stock-odf'):
        return odf_tracker_cls()({})
    raise ValueError(f'unknown row {row!r}')


def stream_for_row(row: str, pcm: np.ndarray, tracker: Any) -> tuple[list[tuple[float, float, float]], str]:
    """Dispatch ``row`` to its stream function and report which path fed it.

    The 2026-09-03 stock-odf/311 incident: a second driver (run_bench_311.py)
    had its own inline copy of this dispatch that fell through to
    ``stream_onset_driven`` for every row except 'odf' -- silently feeding a
    direct-write-only tracker class through the discrete-event path instead.
    ``fed_by`` exists so every caller can assert what actually happened
    rather than trust that whichever dispatch logic it wrote matches this
    one -- see ``assert_fed_by`` below, and never re-implement this
    if/elif chain anywhere else; always call this function.
    """
    if row == 'odf':
        return stream_odf_driven(pcm, tracker), 'direct_ring'
    if row == 'stock-odf':
        return stream_stock_odf_driven(pcm, tracker), 'direct_ring'
    return stream_onset_driven(pcm, tracker), 'discrete_events'


_EXPECTED_FED_BY = {
    'detector': 'discrete_events',
    'odf': 'direct_ring',
    'stock-odf': 'direct_ring',
}


def assert_fed_by(row: str, results: dict[str, dict]) -> None:
    """Raise if any track's recorded ``fed_by`` doesn't match ``row``'s
    expected stream path -- call this on every row before writing a
    results JSON, so a dispatch bug fails loudly instead of producing a
    silently-wrong table (see stream_for_row's own docstring)."""
    expected = _EXPECTED_FED_BY[row]
    bad = {p: r['fed_by'] for p, r in results.items() if r.get('fed_by') != expected}
    if bad:
        sample = dict(list(bad.items())[:3])
        raise AssertionError(
            f'row {row!r}: expected fed_by={expected!r} on every track, '
            f'got mismatches on {len(bad)}/{len(results)} tracks (sample: {sample})'
        )


def run_row(row: str, manifest: list[dict], baseline: dict[str, dict], detector: str,
            cfg: dict[str, Any]) -> dict:
    """Score every manifest track that has a baseline reference on one row."""
    results: dict[str, dict] = {}
    t_start = time.time()
    for m in manifest:
        path = m['path']
        base = baseline.get(path)
        if base is None:
            continue
        ref_bpm = float(base['reference_bpm'])
        pcm = bc.load_pcm_npy(m['npy'])
        tracker = build_tracker(row, detector, cfg)
        ticks, fed_by = stream_for_row(row, pcm, tracker)
        row_result = score_track(ticks, ref_bpm, len(pcm) / SAMPLE_RATE)
        row_result['note'] = base.get('note', '')
        row_result['path'] = path
        row_result['fed_by'] = fed_by
        results[path] = row_result
        logger.info('%-10s %-44s ref %6.1f p50 %7.2f acc1 %-5s acc2 %-5s fold %-8s', row,
                    Path(path).name[:44], ref_bpm, row_result['p50'], row_result['acc1'],
                    row_result['acc2'], row_result['fold'])
    logger.info('-- %s: %d tracks in %.0fs', row, len(results), time.time() - t_start)
    return results


def rows_meta(rows: list[str], detector: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """Per-row detector provenance for the output's ``meta.rows``."""
    return {row: bd.detector_meta(row_detector(row, detector), cfg if row == 'detector' else {})
            for row in rows}


def build_parser() -> argparse.ArgumentParser:
    """Command-line options."""
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    bc.add_common_args(ap, 'corpus folder holding bench_pcm/manifest.json and '
                           f'{bc.BASELINE_CSV_NAME}')
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--rows', default='detector', help=f'comma list from {", ".join(ROWS)}')
    return ap


def main(argv: list[str] | None = None) -> int:
    """Run the rows; 0 on success, 2 on a setup error."""
    args = build_parser().parse_args(argv)
    try:
        rows = bc.parse_names(args.rows, set(ROWS), 'row')
        out_path = bc.resolve_out(args.out, 'run_bench', args.update_committed_results)
        if not args.corpus.expanduser().is_dir():
            raise bc.BenchError(f'--corpus {args.corpus} must be a corpus folder')
        manifest = bc.load_manifest(bc.find_manifest(args.corpus))
        baseline_rows = bc.read_csv(bc.find_csv(args.corpus, bc.BASELINE_CSV_NAME),
                                    ('path', 'reference_bpm'))
        cfg = bc.read_detector_cfg(args.detector_cfg)
        meta = bc.run_meta('run_bench', args.corpus.expanduser().resolve(),
                           bd.detector_meta(args.detector, cfg), args)
        meta['rows'] = rows_meta(rows, args.detector, cfg)
    except (bc.BenchError, bd.DetectorUnavailable) as exc:
        logger.error('%s', exc)
        return 2
    baseline = {r['path']: r for r in baseline_rows}
    if args.limit:
        manifest = manifest[: args.limit]

    all_results: dict[str, dict[str, dict]] = {}
    for row in rows:
        all_results[row] = run_row(row, manifest, baseline, args.detector, cfg)
        assert_fed_by(row, all_results[row])

    bc.write_json_atomic(out_path, {'meta': meta, 'results': all_results})
    logger.info('done -> %s', out_path)
    return 0


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    raise SystemExit(main())
