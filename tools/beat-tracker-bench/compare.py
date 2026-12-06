"""Acc1/Acc2 side by side for bench output files, old or new.

Reads any mix of this bench's result JSONs -- a new run from one of the
drivers (``{'meta', 'results': {row: {track: row}}}``) or a committed
September 2026 file (``results/batch_311_*.json``,
``onset-prototype/results_51track.json``, ``results_311track.json``,
``results/bench_v2_results_*.json``) -- and prints, per table, how many
tracks it scored and its Acc1 / Acc2 recomputed from ``p50`` and
``reference_bpm`` (so every file is scored the same way).  Acc2 is printed
for both ladders the committed results use: ``Acc2s`` is SUMMARY.md's
(2x, 1/2x, 3/2x, 2/3x, 4/3x, 3/4x; its madmom / BTrack / v3 numbers) and
``Acc2f`` is the full fold table in ``bench_common`` (adds 3x, 1/3x, 5/4x,
4/5x; onset_prototype.md's numbers).  Committed ``batch_311`` files also yield the old detector's
replay columns (``v3_p50_seed1``, ``v3_p50_seed2``, ``v2_p50``) as tables.

The last block repeats every table on the tracks all tables share, which is
the fair comparison (the replay columns are scored there but do not narrow
it).  Tracks match by full path, or by file name with
``--match-by name`` (when the corpus moved).  Files without
``reference_bpm`` (``bench_v2_results_*.json``) list as having no references.
Read-only: it never writes.

    .venv/bin/python tools/beat-tracker-bench/compare.py \\
        tools/beat-tracker-bench/results/batch_311_madmom.json new_run.json
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bench_common as bc  # noqa: E402 -- sibling module beside this script

logger = logging.getLogger(__name__)

_EXTRA_COLUMNS = ('v3_p50_seed1', 'v3_p50_seed2', 'v2_p50')
# SUMMARY.md's Acc2 ladder: "±4% of a fold-related tempo -- 2×, ½×, 3/2×,
# 2/3×, 4/3×, 3/4×" (plus 1:1).
_SUMMARY_RATIOS = (1.0, 2.0, 0.5, 1.5, 2.0 / 3.0, 4.0 / 3.0, 0.75)
Table = dict[str, dict[str, Any]]


def _is_rows(d: Any) -> bool:
    return isinstance(d, dict) and bool(d) and all(
        isinstance(v, dict) and 'p50' in v for v in d.values())


def load_tables(path: Path) -> dict[str, Table]:
    """``{label: {track: row}}`` from one result file of any known shape."""
    data = json.loads(path.read_text(encoding='utf-8'))
    body = data.get('results', data) if isinstance(data, dict) else {}
    if _is_rows(body):
        tables = {path.stem: body}
    else:
        tables = {f'{path.stem}:{k}': v for k, v in body.items() if _is_rows(v)}
    for label, rows in list(tables.items()):
        for col in _EXTRA_COLUMNS:
            alt = {p: {**r, 'p50': r[col]} for p, r in rows.items() if r.get(col)}
            if alt:
                tables[f'{label}:{col}'] = alt
    return tables


def score(rows: Table, keep: set[str] | None, key: Any) -> tuple[int, int, int, int]:
    """(n with a reference, Acc1, Acc2 SUMMARY ladder, Acc2 full ladder) counts."""
    n = a1 = a2s = a2f = 0
    for p, r in rows.items():
        if keep is not None and key(p) not in keep:
            continue
        ref = float(r.get('reference_bpm') or 0.0)
        if ref <= 0.0:
            continue
        p50 = float(r['p50'])
        _, acc1, acc2 = bc.fold_classify(p50, ref)
        summary = p50 > 0 and any(abs(p50 - ref * x) / (ref * x) <= 0.04 for x in _SUMMARY_RATIOS)
        n, a1, a2s, a2f = n + 1, a1 + acc1, a2s + summary, a2f + acc2
    return n, a1, a2s, a2f


def _pct(k: int, n: int) -> str:
    return f'{100 * k / n:5.1f}% ({k})'


def _line(label: str, n: int, a1: int, a2s: int, a2f: int) -> str:
    if n == 0:
        return f'{label:52} n=0 (no reference_bpm)'
    return (f'{label:52} n={n:4d}  Acc1 {_pct(a1, n)}  Acc2s {_pct(a2s, n)}  '
            f'Acc2f {_pct(a2f, n)}')


def main(argv: list[str] | None = None) -> int:
    """Print the comparison; 2 if a file cannot be read."""
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('files', nargs='+', type=Path)
    ap.add_argument('--match-by', choices=('path', 'name'), default='path')
    args = ap.parse_args(argv)
    key = (lambda p: Path(p).name) if args.match_by == 'name' else (lambda p: p)
    tables: dict[str, Table] = {}
    for f in args.files:
        try:
            tables.update(load_tables(f.expanduser().resolve()))
        except (OSError, ValueError) as exc:
            logger.error('%s: %s', f, exc)
            return 2
    for label, rows in tables.items():
        logger.info('%s', _line(label, *score(rows, None, key)))
    # Replay columns (v2_p50 covers only 52 tracks) are scored on the shared set
    # but do not shrink it.
    sets = [{key(p) for p in rows} for label, rows in tables.items()
            if not label.endswith(_EXTRA_COLUMNS)]
    common = set.intersection(*sets) if sets else set()
    logger.info('\n-- on the %d tracks all tables share (match by %s):', len(common),
                args.match_by)
    for label, rows in tables.items():
        logger.info('%s', _line(label, *score(rows, common, key)))
    return 0


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    raise SystemExit(main())
