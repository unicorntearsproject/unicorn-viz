# Beat-tracker bench: how to rerun it

Owner: Auto VJ detector work (core seat)
Status: active (drivers revived 2026-12-06, tools audit B-P2-8 / B-P2-9)
Last updated: 2026-12-06

Dev-only tooling. It compares the project's own beat detector
(`BeatTrackerV3`) with open-source trackers on a corpus of real tracks with
known tempos. Nothing here is shipped or listed in `requirements.txt`.

The committed results (`results/`, `onset-prototype/results_*.json`) are
**historical**: the September 2026 run against detector **rc.40** (see
`results/SUMMARY.md` for what they say). They stay as they are until someone
deliberately replaces them. The drivers write elsewhere by default and refuse
to write inside this folder unless you pass `--update-committed-results`.

## What is here

| File | Reads | Writes |
| --- | --- | --- |
| `bridge_v2.py` | pre-decoded corpus (`bench_pcm/`) | churn and lock metrics per tracker; Acc1/Acc2 too when `bench_53_baseline.csv` is present |
| `batch_311.py` | reference CSV + the audio files it lists | the same metrics plus reference, `fold`, `acc1`, `acc2` per tracker |
| `onset-prototype/run_bench.py` | `bench_pcm/` + `bench_53_baseline.csv` | detector / ODF-prototype rows with Acc1/Acc2 and churn |
| `onset-prototype/run_bench_311.py` | reference CSV + audio files | the same rows as `run_bench.py` |
| `prepare_pcm.py` | reference CSV + audio files | a `bench_pcm/` folder and `bench_53_baseline.csv` |
| `compare.py` | any of the result files, old or new | Acc1/Acc2 per table, printed |
| `madmom/`, `btrack/`, `essentia/`, `beatnet/` | | one adapter per external tracker, with its own README |

Trackers in `bridge_v2.py` / `batch_311.py` (`--trackers`, default all):
`detector` (the project's own) and `madmom`, `btrack`, `essentia`,
`beatnet`. Rows in the onset-prototype drivers (`--rows`, default
`detector`): `detector`, `odf`, `stock-odf` (see `run_bench.py`'s docstring).

## The detector under test

`--detector` (every driver):

- `shipped` (default): `drop-ins/auto-vj-01/beat_grid.py`, loaded by path.
  The run fails at once if the auto-vj-01 submodule is not checked out.
- `stock`: `onset-prototype/beat_grid_stock.py`, the frozen rc.40 copy
  (auto-vj-01 commit `dd03ba3`) behind the committed tables.
- `e5`: `onset-prototype/beat_grid_e5.py`, that copy plus the E5 patch.

`--detector-cfg file.json` passes a JSON object as the detector's `cfg`
(default `{}`, as in September). The live app reads its own settings, so to
bench what is live, put the relevant `[auto_vj]` keys in that file, for
example `{"env_source": "dense_complex"}`.

Every output file starts with `meta`: driver, time (US Eastern), corpus,
arguments, and `meta.detector` with the file, its SHA-256,
`detector_version` (`_DETECTOR_VERSION`), `engine_version`,
`auto_vj_01_commit`, `beat_grid_uncommitted_edits` and `cfg`. The
onset-prototype drivers also record `meta.rows`: the `odf` and `stock-odf`
rows always run the frozen e5 class, whatever `--detector` says.

## Preparing a corpus

The old corpus was a session scratch folder that no longer exists. The
tracks and the reference tempos have to be supplied again. A corpus folder
holds these files (the names are the ones the drivers look for):

```text
<corpus>/
  bench_reference_19lists.csv   batch_311.py, run_bench_311.py, prepare_pcm.py
  bench_53_baseline.csv         run_bench.py (and optional for bridge_v2.py)
  bench_pcm/manifest.json       bridge_v2.py, run_bench.py
  bench_pcm/*.npy
```

- **`bench_reference_19lists.csv`**: one row per track. Required columns:
  `track_path` (audio file: 16/32-bit `.wav` is read directly, anything
  else needs `ffmpeg` on `PATH`) and `list` (a group label, such as the genre
  list). Reference tempo: the first non-empty of `owner_resolution_bpm`,
  `tag_bpm`, `essentia_bpm`; rows with none are skipped. Optional:
  `v3_p50_seed1`, `v3_p50_seed2`, `v2_p50` (older detector replay numbers,
  copied through).
- **`bench_pcm/manifest.json`**: a JSON list of `{"path": ..., "npy": ...}`.
  `path` is the track's identity (the key in the output); `npy` is a 48 kHz
  mono float32 NumPy file, relative to the manifest or inside its folder.
- **`bench_53_baseline.csv`**: columns `path` (matching the manifest),
  `reference_bpm`, `note`.

Make the last two from the first:

```bash
.venv/bin/python tools/beat-tracker-bench/prepare_pcm.py \
    --reference /path/to/bench_reference_19lists.csv --corpus /path/to/corpus
```

The September corpus was 311 rows across 19 genre lists (306 distinct
tracks) plus a 51-track subset (a 22-track hard set, house-01, dnb-01). Which
tracks those were is not recorded in this repository; the committed result
files key their rows by the original file paths, which can serve as a list.

## Running it

The `detector` rows need the project venv (they use `unicornviz`). Each
external tracker lives in its own venv, set up as its README says; run the
drivers once per venv, naming only the trackers that venv has. A tracker
whose library is missing is listed under `unavailable` in the output
("tracker X not installed") and the run continues without it.

```bash
# The project's own detector (and anything else this venv has installed):
.venv/bin/python tools/beat-tracker-bench/batch_311.py --corpus /path/to/corpus \
    --trackers detector --out /path/to/new/batch_detector.json

# One external tracker, from its own venv:
tools/beat-tracker-bench/madmom/.venv/bin/python tools/beat-tracker-bench/batch_311.py \
    --corpus /path/to/corpus --trackers madmom --out /path/to/new/batch_madmom.json

# Onset-prototype rows, shipped detector vs the frozen rc.40 copy:
.venv/bin/python tools/beat-tracker-bench/onset-prototype/run_bench_311.py \
    --corpus /path/to/corpus --out /path/to/new/rows_shipped.json
.venv/bin/python tools/beat-tracker-bench/onset-prototype/run_bench_311.py \
    --corpus /path/to/corpus --detector stock --out /path/to/new/rows_rc40.json
```

Common options: `--limit N` (first N tracks), `--max-seconds` (batch
drivers, default 150), `--sr` (`bridge_v2.py` / `batch_311.py`, default
48000). A full run is long (`results/shippability_matrix.md` lists
September's per-track times); run it under `nice -n 10`, and for
`batch_311.py` cap the threads as its docstring shows.

Without `--out`, output goes to
`/mnt/scratch/unicorn-viz/beat-tracker-bench/<driver>_<date>_<time>.json`
(if `/mnt/scratch` exists; otherwise `--out` is required). Output is written
atomically. A path inside `tools/beat-tracker-bench/` is refused unless
`--update-committed-results` is given.

## Comparing with the committed rc.40 tables

```bash
.venv/bin/python tools/beat-tracker-bench/compare.py \
    tools/beat-tracker-bench/results/batch_311_madmom.json \
    tools/beat-tracker-bench/onset-prototype/results_311track.json \
    /path/to/new/batch_detector.json /path/to/new/rows_shipped.json
```

It prints n, Acc1 and Acc2 for every table in the files, then again on the
tracks they all share (match by path, or `--match-by name` if the audio
moved). Acc2 appears twice because September used two ladders: `Acc2s` is
`SUMMARY.md`'s (2x, 1/2x, 3/2x, 2/3x, 4/3x, 3/4x; its madmom, BTrack and v3
numbers) and `Acc2f` adds 3x, 1/3x, 5/4x, 4/5x (`onset_prototype.md`'s
numbers). On the committed files it reproduces the published figures, for
example madmom 76.1% / 96.1% and v3 seed 1 66.0% / 88.9% on 306 tracks.

To replace the committed results, rerun on the same corpus, write with
`--update-committed-results`, and update `results/SUMMARY.md` (detector
version and commit) in the same commit.

## External trackers

None is installed by this tooling. Each needs its own venv, as its README
describes. Licences as recorded in `results/shippability_matrix.md` and the
adapter READMEs:

| Tracker | What to install | Code licence | Weights licence |
| --- | --- | --- | --- |
| madmom | madmom built from source (main at `27f032e`, the PyPI 0.16.1 sdist is broken); `madmom/install.sh` | BSD 2-clause | CC BY-NC-SA 4.0 (non-commercial) |
| BTrack | BTrack's C++ core plus the custom pybind11 module `btrack_streaming` built from `btrack/btrack_streaming.cpp` (`btrack/README.md`, "Exact build command used") | GPL-3.0-or-later | n/a |
| Essentia | `essentia==2.1b6.dev1389` (`essentia/requirements.txt`) | AGPL-3.0 | n/a |
| BeatNet | `BeatNet` with madmom and librosa (`beatnet/README.md`, plus its compatibility patches) | CC BY 4.0 | CC BY 4.0 |

All four are dev-only: none of them may be imported by the app.
