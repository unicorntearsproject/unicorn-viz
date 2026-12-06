"""Build the pre-decoded part of a bench corpus from a reference CSV.

``bridge_v2.py`` and ``onset-prototype/run_bench.py`` read pre-decoded
audio (``bench_pcm/manifest.json`` + one 48 kHz mono float32 ``.npy`` per
track) and, for ``run_bench.py``, ``bench_53_baseline.csv``.  This script
makes both from a ``bench_reference_19lists.csv``-style CSV: every row's
``track_path`` is decoded (``.wav`` with the standard library, anything
else through ``ffmpeg``), capped at ``--max-seconds``, and saved as
``bench_pcm/NNNN.npy``; the baseline gets ``path``, ``reference_bpm`` (the
usual owner > tag > essentia ladder) and ``note`` (the row's ``list``).

    .venv/bin/python tools/beat-tracker-bench/prepare_pcm.py \\
        --reference /path/to/bench_reference_19lists.csv --corpus /path/to/corpus_dir

Writes only inside ``--corpus``, which must not be inside this folder.
Rows whose audio fails to decode or that have no reference are listed and
left out.
"""
from __future__ import annotations

import argparse
import csv
import logging
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bench_common as bc  # noqa: E402 -- sibling module beside this script

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    """Decode the tracks; 0 on success, 2 on a setup error."""
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--reference', required=True, type=Path,
                    help=f'reference CSV ({bc.REFERENCE_CSV_NAME} columns)')
    ap.add_argument('--corpus', required=True, type=Path, help='corpus folder to fill')
    ap.add_argument('--max-seconds', type=float, default=150.0)
    ap.add_argument('--limit', type=int, default=None)
    args = ap.parse_args(argv)
    corpus = args.corpus.expanduser().resolve()
    try:
        if corpus.is_relative_to(bc.BENCH_ROOT):
            raise bc.BenchError(f'refusing to write a corpus inside {bc.BENCH_ROOT}')
        rows = bc.read_csv(bc.find_csv(args.reference, bc.REFERENCE_CSV_NAME),
                           ('track_path', 'list'))
    except bc.BenchError as exc:
        logger.error('%s', exc)
        return 2
    if args.limit:
        rows = rows[: args.limit]
    pcm_dir = corpus / bc.PCM_DIR_NAME
    pcm_dir.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, str]] = []
    baseline: list[tuple[str, float, str]] = []
    for i, row in enumerate(rows):
        path = row['track_path']
        ref = bc.reference_bpm(row)
        pcm, reason = bc.decode_audio(path, bc.PCM_SAMPLE_RATE, args.max_seconds)
        if pcm is None or ref is None:
            logger.warning('[%d/%d] SKIP %s reason=%s', i + 1, len(rows), path,
                           reason or 'no_reference')
            continue
        npy = f'{i:04d}.npy'
        np.save(pcm_dir / npy, pcm.astype(np.float32))
        manifest.append({'path': path, 'npy': npy})
        baseline.append((path, ref[0], row['list']))
    bc.write_json_atomic(pcm_dir / bc.MANIFEST_NAME, manifest)
    tmp = corpus / f'.{bc.BASELINE_CSV_NAME}.partial'
    with open(tmp, 'w', newline='', encoding='utf-8') as fh:
        writer = csv.writer(fh)
        writer.writerow(['path', 'reference_bpm', 'note'])
        writer.writerows(baseline)
    tmp.replace(corpus / bc.BASELINE_CSV_NAME)
    logger.info('wrote %d of %d tracks to %s', len(manifest), len(rows), corpus)
    return 0


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    raise SystemExit(main())
