"""Follow-up driver: ``run_bench.py``'s rows over a reference-CSV corpus.

The September 2026 run used the 311-track / 19-list reference set
(``bench_reference_19lists.csv``, the same file ``batch_311.py`` reads);
any CSV with its columns works.  Each track is decoded here (16/32-bit
``.wav`` with the standard library, anything else through ``ffmpeg``) to
48 kHz mono float32, capped at ``--max-seconds``.  Rows, detector choice
and scoring are ``run_bench.py``'s (``stream_for_row`` / ``score_track``),
so the two drivers cannot drift apart.

Reference per row, first non-empty wins: ``owner_resolution_bpm`` >
``tag_bpm`` > ``essentia_bpm``.  A track that fails to decode aborts the
run before anything is written (the 2026-09-03 incident: 83/311 silent
decode failures); a track with no reference is skipped and listed.

Run with the project venv::

    .venv/bin/python tools/beat-tracker-bench/onset-prototype/run_bench_311.py \\
        --corpus <csv or dir> [--out <file.json>] [--rows detector,odf]
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import run_bench as rb  # noqa: E402 -- sibling driver; also puts the bench folder on sys.path

bc = rb.bc
bd = rb.bd
logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    """Command-line options."""
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    bc.add_common_args(ap, f'reference CSV, or a folder holding {bc.REFERENCE_CSV_NAME}')
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--max-seconds', type=float, default=150.0)
    ap.add_argument('--rows', default='detector', help=f'comma list from {", ".join(rb.ROWS)}')
    return ap


def main(argv: list[str] | None = None) -> int:
    """Run the rows; 0 on success, 2 on a setup error, 1 on decode failures."""
    args = build_parser().parse_args(argv)
    try:
        row_names = bc.parse_names(args.rows, set(rb.ROWS), 'row')
        out_path = bc.resolve_out(args.out, 'run_bench_311', args.update_committed_results)
        csv_path = bc.find_csv(args.corpus, bc.REFERENCE_CSV_NAME)
        rows = bc.read_csv(csv_path, ('track_path', 'list'))
        cfg = bc.read_detector_cfg(args.detector_cfg)
        meta = bc.run_meta('run_bench_311', csv_path, bd.detector_meta(args.detector, cfg), args)
        meta['rows'] = rb.rows_meta(row_names, args.detector, cfg)
    except (bc.BenchError, bd.DetectorUnavailable) as exc:
        logger.error('%s', exc)
        return 2
    if args.limit:
        rows = rows[: args.limit]

    all_results: dict[str, dict[str, dict]] = {name: {} for name in row_names}
    skipped: list[dict] = []
    t_start = time.time()
    for i, row in enumerate(rows):
        path = row['track_path']
        ref = bc.reference_bpm(row)
        pcm, reason = bc.decode_audio(path, rb.SAMPLE_RATE, args.max_seconds)
        if pcm is not None and pcm.size < rb.BLOCK:
            reason = 'too_short'
        if reason is None and ref is None:
            reason = 'no_reference'
        if reason is not None or pcm is None or ref is None:
            skipped.append({'path': path, 'reason': reason or 'decode_failed'})
            logger.warning('[%d/%d] SKIP %s reason=%s', i + 1, len(rows), Path(path).name[:50],
                           reason)
            continue
        refbpm, rung = ref
        dur = len(pcm) / rb.SAMPLE_RATE
        for name in row_names:
            tracker = rb.build_tracker(name, args.detector, cfg)
            ticks, fed_by = rb.stream_for_row(name, pcm, tracker)
            result = rb.score_track(ticks, refbpm, dur)
            result.update({'list': row['list'], 'reference_rung': rung, 'path': path,
                           'fed_by': fed_by})
            all_results[name][path] = result
            logger.info('[%d/%d] %-9s %-16s %-38s ref %6.1f(%s) p50 %7.2f acc1 %-5s acc2 %-5s',
                        i + 1, len(rows), name, row['list'], Path(path).name[:38], refbpm, rung,
                        result['p50'], result['acc1'], result['acc2'])

    for name, results in all_results.items():
        rb.assert_fed_by(name, results)

    decode_failures = [s for s in skipped if s['reason'] != 'no_reference']
    if decode_failures:
        logger.error('%d/%d tracks failed to decode -- refusing to write a partial-coverage '
                     'table (no_reference skips are excluded from this check). Sample: %s',
                     len(decode_failures), len(rows), decode_failures[:5])
        return 1

    bc.write_json_atomic(out_path, {'meta': meta, 'results': all_results, 'skipped': skipped})
    logger.info('done %d/%d tracks (%d skipped) in %.0fs -> %s', len(rows) - len(skipped),
                len(rows), len(skipped), time.time() - t_start, out_path)
    return 0


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    raise SystemExit(main())
