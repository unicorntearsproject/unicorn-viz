"""Batch runner: every requested tracker over a reference-CSV corpus.

The September 2026 run used the 311-track / 19-list reference set
(``bench_reference_19lists.csv``); any CSV with the same columns works.
Each track is decoded by this script (16/32-bit ``.wav`` with the standard
library, anything else through ``ffmpeg``) to mono float32 at ``--sr``,
capped at ``--max-seconds`` (default 150 s, matching training-kit-01's
``bpm_eval.py --max-duration`` convention), then streamed through the
project's own detector (``detector``) and the external trackers.

Reference per row, first non-empty wins: ``owner_resolution_bpm`` >
``tag_bpm`` > ``essentia_bpm``.  Optional columns ``v3_p50_seed1``,
``v3_p50_seed2`` and ``v2_p50`` (the old detector's replay numbers) are
copied through when present.  Each row gets the ``bridge_v2.churn_row``
metrics plus ``fold`` / ``acc1`` / ``acc2`` against the reference.

Input (``--corpus``): the CSV file, or a folder holding
``bench_reference_19lists.csv``; see README.md.  Output: one JSON file
(``--out``), never inside this folder unless ``--update-committed-results``.

For a full run, cap the CPU the way the original run did::

    OMP_NUM_THREADS=8 OPENBLAS_NUM_THREADS=8 MKL_NUM_THREADS=8 \\
    taskset -c 0-7 nice -n 10 <venv>/bin/python batch_311.py --corpus ... --out ...
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bench_common as bc  # noqa: E402 -- sibling modules beside this script
import bench_detector as bd  # noqa: E402
import bridge_v2 as bv2  # noqa: E402

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = ('track_path', 'list')


def _opt_float(row: dict[str, str], key: str) -> float | None:
    v = (row.get(key) or '').strip()
    return float(v) if v else None


def build_parser() -> argparse.ArgumentParser:
    """Command-line options."""
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    bc.add_common_args(ap, f'reference CSV, or a folder holding {bc.REFERENCE_CSV_NAME}')
    ap.add_argument('--trackers', default=','.join(bv2.tracker_names()),
                    help=f'comma list from {", ".join(bv2.tracker_names())} (default: all)')
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--sr', type=int, default=48000)
    ap.add_argument('--max-seconds', type=float, default=150.0)
    return ap


def main(argv: list[str] | None = None) -> int:
    """Run the batch; 0 on success, 2 on a setup error, 1 if no tracker could run."""
    args = build_parser().parse_args(argv)
    try:
        names = bc.parse_names(args.trackers, set(bv2.tracker_names()), 'tracker')
        out_path = bc.resolve_out(args.out, 'batch_311', args.update_committed_results)
        csv_path = bc.find_csv(args.corpus, bc.REFERENCE_CSV_NAME)
        rows = bc.read_csv(csv_path, REQUIRED_COLUMNS)
        cfg = bc.read_detector_cfg(args.detector_cfg)
        meta = bc.run_meta('batch_311', csv_path, bd.detector_meta(args.detector, cfg), args)
    except (bc.BenchError, bd.DetectorUnavailable) as exc:
        logger.error('%s', exc)
        return 2
    if args.limit:
        rows = rows[: args.limit]

    runners, unavailable = bv2.prepare_runners(names, args.detector, cfg, args.sr)
    if not runners:
        logger.error('no tracker could run here; nothing written')
        return 1
    results: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in runners}
    skipped: list[dict[str, str]] = []
    t_start = time.time()
    for i, row in enumerate(rows):
        path = row['track_path']
        ref = bc.reference_bpm(row)
        pcm, reason = bc.decode_audio(path, args.sr, args.max_seconds)
        if pcm is not None and pcm.size < bc.BLOCK:
            reason = 'too_short'
        if reason is None and ref is None:
            reason = 'no_reference'
        if reason is not None or pcm is None or ref is None:
            skipped.append({'path': path, 'reason': reason or 'decode_failed'})
            logger.warning('[%d/%d] SKIP %s reason=%s', i + 1, len(rows), Path(path).name[:50],
                           reason)
            continue
        refbpm, rung = ref
        dur = len(pcm) / args.sr
        for name, run in runners.items():
            out = {
                'list': row['list'],
                'reference_bpm': refbpm,
                'reference_rung': rung,
                'v3_p50_seed1': _opt_float(row, 'v3_p50_seed1'),
                'v3_p50_seed2': _opt_float(row, 'v3_p50_seed2'),
                'v2_p50': _opt_float(row, 'v2_p50'),
            }
            out.update(bv2.churn_row(run(pcm), dur))
            out['fold'], out['acc1'], out['acc2'] = bc.fold_classify(out['p50'], refbpm)
            results[name][path] = out
            logger.info('[%d/%d] %-8s %-14s %-40s ref %6.1f(%s) p50 %7.2f', i + 1, len(rows),
                        name, row['list'], Path(path).name[:40], refbpm, rung, out['p50'])

    bc.write_json_atomic(out_path, {'meta': meta, 'results': results, 'skipped': skipped,
                                    'unavailable': unavailable})
    logger.info('done %d/%d tracks (%d skipped) in %.0fs -> %s', len(rows) - len(skipped),
                len(rows), len(skipped), time.time() - t_start, out_path)
    return 0


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    raise SystemExit(main())
