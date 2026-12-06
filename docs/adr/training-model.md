# ADR: Auto VJ Training & Model Tuning

Owner: unicorn-viz maintainers
Status: Active
Last updated: 2026-12-05

This document records architectural decisions for the Auto VJ training pipeline:
corpus design, scoring, packager logic, headless session infrastructure, and
tuning protocol.  Update it whenever touching
`drop-ins/training-kit-01/tools/package_training_set.py`,
`drop-ins/training-kit-01/tools/training_daemon.py`,
`drop-ins/training-kit-01/tools/training/training_lib.py`,
`drop-ins/training-kit-01/tools/training/sync_corpus_from_logs.py`,
`drop-ins/training-kit-01/tools/promote_weights.py`, scorecard thresholds,
LLM scoring, Schmidt trigger constants, or adding / changing a training
workflow step.

---

## Corpus Architecture

**Decision: two-corpus design (live + sequence)**

| Corpus | File pattern | Shape | Purpose |
| ------ | ------------ | ----- | ------- |
| Live | `live-corpus-<ts>.jsonl` | One row per track (upserted) | Per-track feature aggregates for ridge model |
| Sequence | `sequence-corpus-<ts>.jsonl` | One row per beat / keyframe event | Time-series for future section / drop models |

The live corpus is keyed by Spotify track ID and upserted in memory; only one
row per track reaches the file.  The sequence corpus appends a heartbeat row
per beat (capped at ~2 rows/s) plus immediate keyframe rows on director events.

**Do not mix these into the same model fit without aggregating the sequence
corpus to one row per track first** — long tracks would otherwise dominate the
ridge regression.

---

## Lock Coverage Metric

**Decision: `bpm_confidence >= 0.45` as the "locked" definition**

`BeatTracker` has no `beat_index` property — `getattr(grid, 'beat_index', -1)`
always returns -1.  The old `beat_index >= 0` metric was permanently 0%.

Replaced in both `_build_detector_payload` and `_write_scorecard` with:

```python
float(row.get('bpm_confidence', 0.0) or 0.0) >= _BPM_LOCK_CONFIDENCE_FLOOR
```

`_BPM_LOCK_CONFIDENCE_FLOOR = 0.45` — midpoint between the Schmidt trigger
release (0.28) and gain (0.52) thresholds.  **Keep this value in sync with the
Schmidt trigger constants in `auto_vj.py`** if those change.

---

## Scorecard Lock Rating

`_score_lock_quality(beat_lock_pct, bpm_conf_med)` rubric:

| Score | Coverage required | Median confidence |
| ----- | ----------------- | ----------------- |
| 5 | ≥ 70% | ≥ 0.60 |
| 4 | ≥ 45% | ≥ 0.45 |
| 3 | ≥ 25% | ≥ 0.30 |
| 2 | ≥ 10% | any |
| 1 | < 10% | any |

Adjust these thresholds if the natural equilibrium confidence (0.375) shifts
after phase_tol or coherence window changes.

---

## LLM Scoring Pipeline

**Decision: GPT-4o primary, claude-opus-4-8 fallback; three subsystems scored in one prompt**

Detection order: `OPENAI_API_KEY` → `ANTHROPIC_API_KEY`.

### Detector (PART 1)

Scores 5 dimensions:

1. `lock_stability` — persistence of beat lock, low churn
2. `tempo_plausibility` — BPM range believable for genre
3. `confidence_reliability` — confidence correlates with actual lock behaviour
4. `musical_alignment` — beat grid aligns with perceived musical structure
5. `external_agreement` — alignment with Essentia reference BPM (always null
   as of 2026-08-14 — see "Fake Essentia Reference BPM Removed" below; no
   real independent BPM source is currently captured anywhere in the
   corpus, so this dimension has nothing to score against)

Per-song `lock_coverage_pct` in the LLM payload uses the same
`_BPM_LOCK_CONFIDENCE_FLOOR = 0.45` threshold as the scorecard.

### Recommender (PART 2) — added 2026-06-20

Scores 4 dimensions:

1. `profile_accuracy` — recommended profiles match actual music genre/tempo
2. `switch_timing` — profile switches happen at sensible BPM/energy transitions
3. `hint_integration` — active profile's BPM hint range aligns with detected BPM
4. `mismatch_management` — rate of recommendation ≠ active profile is reasonable

Payload contains: `stats` (switch count, mismatch_pct, hint_alignment_pct,
recommended vs actual distribution) and `switch_history` (up to 30 switches with
BPM/confidence context and what was being recommended at each switch point).

Output: `recommender_score.{json,md}` written alongside `detector_score.*` and
`director_score.*`.

LLM quality score for recommender replaces the local reversal-rate formula in
the score table when available.

### Director (PART 3)

Scores 4 dimensions:

1. `build_quality` — build entries triggered at genuinely rising energy
2. `drop_quality` — drops/impacts fired at high-energy moments
3. `energy_coherence` — audio signals justify each director action
4. `opportunity_usage` — director acts on high-energy windows

Unicode fix (2026-06-20): GPT-4o was returning en-dashes (U+2013) in
display names as DC3 control characters (U+0013).  The packager now restores
display fields from the original payload after JSON extraction, keyed by song
`key`, before writing `detector_score.json`.

---

**2026-08-18 — drop trigger/sustain split reaches the pipeline** (auto-vj
rc.97 / detector rc.35 / director rc.11; training-kit 0.31.0). Drop entry
and fizzle now read `impact_novelty`/`drop_sustain` instead of the
`drop_score` composite (default; `drop_signal_engine = 'legacy'` reverts).
Pipeline changes, all same-commit with the code per the standing sync
rules: the four new per-mood director tunables added to
`_DIRECTOR_CONSTANT_DEFAULTS` and nine new detector constants to
`_DETECTOR_CONSTANT_DEFAULTS` (live readers pick real values up by name);
the LLM prompt's band_blend text corrected (it stated the now-reverted
`0.7/0.2/0.1` weights) and taught which signals gate drops now; the
auto-generated scorecard gains a "Drop Trigger/Sustain Split" section
(entry-path counters, fizzle-path counters, per-session signal medians);
`analyze_autovj_log.py` reports the split signals and bases its
missed-drop heuristic on `impact_novelty` when present.

## Packaging Workflow

**Decision: immutable timestamped buckets, auto-incremented letters**

```
assets/training/sets/
  <YYYYMMDD>-<playlist-slug>/   ← set directory (one per playlist × date)
    a/                           ← first session (auto-incremented)
    b/                           ← second session
    ...
      live-corpus-<ts>.jsonl
      sequence-corpus-<ts>.jsonl
      scorecard.md
      detector_score.json
      *.log  (all files from logs/)
      screenshots/   (if present)
      recordings/    (if present)
```

Never manually move corpus files.  Always use
`drop-ins/training-kit-01/tools/package_training_set.py`.
The script moves screenshots and recordings in addition to corpus and logs.

CLI non-interactive mode (used by daemon):

```bash
python drop-ins/training-kit-01/tools/package_training_set.py \
    --no-prompt \
    --set-name 20260620-classic-house-2025-2026 \
    --session-notes "baseline run post-tactus-fix"
```

---

## Headless Training Daemon

**Decision: Spotify desktop app (snap) under Xvfb — not spotifyd**

`spotifyd` rejected in favour of the real Spotify app because:
- spotifyd has no crossfade or automix → training data does not represent real listening
- Spotify desktop app appears as a Spotify Connect device → operator controls it remotely
- Full crossfade and DJ-mode continuity → more representative training audio

Infrastructure stack:
1. `pactl load-module module-null-sink sink_name=unicorn-training` — audio isolation
2. `Xvfb :99` — virtual framebuffer (no GPU, Mesa llvmpipe for unicorn-viz)
3. `spotify --no-zygote --disable-gpu` with `PULSE_SINK=unicorn-training`
4. `python -m unicornviz --audio-device unicorn-training` with `DISPLAY=:99 LIBGL_ALWAYS_SOFTWARE=1`
5. Auto-packager runs on unicorn-viz exit

Session directory naming: `<YYYYMMDD>-<playlist-slug>` built from
`--playlist-name` argument by `_slugify()` in
`drop-ins/training-kit-01/tools/training_daemon.py`.

---

## Genre / Audio Profile Protocol

**Decision: always set `[audio] profile` before a training session**

The BPM prior and search range cap (`bpm_hint_max`) must match the genre being
trained.  Without it, the detector uses the wrong prior and corpus BPM data is
unreliable.

| Genre | `[audio] profile` | Expected BPM median | bpm_hint_max |
| ----- | ----------------- | ------------------- | ------------ |
| Classic / tech house | `house` | 120–128 | — |
| Deep house | `deep_house` | 118–124 | 124 |
| Chillstep / downtempo | `chillstep` | 85–105 | 108 |
| Trance | `trance` | 130–142 | — |
| Synthwave / retrowave | `synthwave` | 90–110 | 118 |

`generic` is disabled from discovery (2026-08-03; see `AudioProfile.enabled` /
`enabled_profiles()` in `unicornviz/audio/profiles.py`) -- do not set it as a
training session's `[audio] profile` going forward; pick the closest real
genre profile instead. It remains resolvable by direct config reference if
something still needs it explicitly.

Set in the training deploy's `config.toml`.  Recovery: `Alt+A` cycles profiles
in-session, recorded in the corpus `audio_profile_key` field.

---

## Tuning Protocol

One axis of change per session batch.  Recommended sequence:

1. **Baseline** — two sessions with current settings, same playlist.
2. **Candidate** — two sessions with exactly one parameter changed.
3. **Decision** — compare scorecard BPM median, lock coverage, churn, LLM score.
4. If candidate wins: commit + update this ADR's Superseded section.
5. If candidate loses: revert + record reason here.

Do not stack parameter changes before confirming the first one.

---

## Local Detector Stability Scoring

`_compute_local_scores()` scores BPM lock churn as a 1–5 stability dimension:

```python
det_stability = _score_1_to_5(churn_per_hr, [150, 350, 650, 1000], higher_is_better=False)
```

| Score | Churn/hr | Observed baseline |
| ----- | -------- | ----------------- |
| 5 | ≤ 150 | house/a (2026-06-20, ambient misprofile) ~130 |
| 4 | ≤ 350 | chillstep sessions 246–311 |
| 3 | ≤ 650 | house/c (2026-06-20, crossfade ON) 612 |
| 2 | ≤ 1000 | house/b (2026-06-20) 849 |
| 1 | > 1000 | pre-fix era sessions 3000–3700 |

**Previous thresholds `[15, 40, 80, 150]` were orders-of-magnitude too tight** —
every real session scored 1/5.  Recalibrated 2026-06-20 against 12 packaged
sessions.  Update these when the Schmidt trigger or beat-tracker v2 is retuned
substantially.

---

## Baseline Quality Targets (house, June 2026)

These targets represent the floor for proceeding to the 50-session automated run:

| Metric | Target |
| ------ | ------ |
| BPM median | 118–130 |
| Lock event churn | < 100 / session |
| Beat lock coverage (conf ≥ 0.45) | > 20% |
| LLM overall score | ≥ 3.0 / 5 |

Update targets as the detector improves.

---

## Target-Label Mechanism — Manual-Override Penalty (2026-07-18)

**Decision: manual recommender overrides are the implicit `target_score` label**

`fit_ridge_weights()` (`training_lib.py`) has always needed a `target_column`
to fit against, but nothing produced one — `training-capture-strategy.md`
finding #5 flagged this gap in June 2026 and it stayed open. The fix follows
that doc's own proposal and `INTELLIGENCE_TRAINING.md`'s L4 note that human
overrides are "the highest-signal training data we have":

- `auto_vj.py`'s `cycle_profile()` now tags a manual profile switch with
  `reason='manual_override'` on the `profile_switch` sequence-corpus
  keyframe it already emitted (cycling back to `'auto'` re-enables the
  decider but fires no keyframe, so it carries no label either way).
- `training_lib.compute_override_target_scores(sequence_corpus_paths,
  penalty_per_override=0.4)` scans sequence-corpus files for that tag,
  grouped by `spotify_track_id`: no override during a track → `target_score
  = 1.0`; each override subtracts `penalty_per_override`, floored at `0.0`.
  A track never observed in the sequence corpus gets **no score at all**
  (not assumed 1.0) — `fit_ridge_weights()` already skips rows missing the
  target column, so sparse labeling degrades gracefully.
- `sync_corpus_from_logs.py` wires this in: `--sequence-corpus` (default
  glob `assets/training/corpus/sequence-corpus*.jsonl`) and
  `--override-penalty` (default `training_lib.DEFAULT_OVERRIDE_PENALTY =
  0.4`) control it; the sync report gained a `tracks_labeled` count.

`0.4` is a first-pass, hand-picked constant, not yet validated against real
override-timing data — see the L4 "reward = absence of correction within K
seconds" idea in `INTELLIGENCE_TRAINING.md` for a future time-weighted
refinement once real labeled sessions exist to tune against.

---

## Recommender Weight Promotion (2026-07-18)

**Decision: promoted weights live in `auto-vj-01/weights/`, loaded once at startup, never automatically**

Blocker #3 on the Essentia offline pipeline was that nothing consumed
`fit_ridge_weights()`'s output. Rather than have `auto_vj.py` read
training-kit-01's output directly (a drop-in-to-drop-in runtime dependency,
against the independence rules), the fitted weights are **promoted**: a
deliberate, human-triggered copy from training-kit-01's offline output into
auto-vj-01's own directory.

- `auto_vj.py._DEFAULT_RECO_WEIGHTS` names the 13 composite-score terms
  (`lock_rate`, `tempo_fit`, `band_fit`, `centroid_fit`, `zcr_fit`,
  `onset_fit`, `spectral_shape_fit`, `kick_regularity_fit`, `top_cand_fit`,
  `mean_conf`, `mean_dconf`, `vocal_hnr_fit`, `vocal_fmr_fit`) with their
  current hand-tuned values; `_load_recommender_weights()` reads
  `drop-ins/auto-vj-01/weights/recommender-weights.json` at controller
  `__init__` and overrides only the keys present there — a missing or
  malformed file falls back to the defaults entirely.
- `drop-ins/training-kit-01/tools/promote_weights.py <fitted.json>`
  validates the fitted file's shape, archives whatever is currently active
  into `weights/archive/recommender-weights-<UTC timestamp>.json`, and
  writes the new file as the active one. A fresh offline fit has zero
  effect on a live session until this is run by hand.
- `package_training_set.py`'s LLM tuning prompt mirrors
  `_DEFAULT_RECO_WEIGHTS` as `_RECO_WEIGHT_DEFAULTS` (comment-linked, not
  imported — training-kit-01 must not hard-depend on auto-vj-01 either) and
  now renders it through one `_format_reco_weights_line()` helper used in
  both prompt locations that used to be separately hand-typed and could
  drift from each other.

Weights take effect only on the **next Auto VJ startup** — there is no
hot-reload, matching the same "load once at init" pattern as
`unicornviz.audio.profiles.PROFILES`.

---

## Shadow-Engine Scorecard Comparison (2026-07-18)

**Decision: `_build_shadow_comparison()` summarizes active-vs-shadow divergence per session, omitted when absent**

Companion to `docs/adr/vj-system.md`'s "BeatTracker v3 — Frozen Tempo Prior +
Shadow-Mode A/B": when `[auto_vj] beat_tracker_shadow_engine` is set, every
sequence-corpus row carries `bpm_shadow`/`confidence_shadow`/`shadow_engine`
alongside the active engine's own `bpm`/`bpm_confidence`.
`_build_shadow_comparison(seq_rows)` in `package_training_set.py` reduces
these into one summary (`bpm_delta_median`, `bpm_agreement_pct` at a 2 BPM
tolerance, `active_confidence_median`, `shadow_confidence_median`) attached
to the detector payload as `shadow_engine_comparison`.

Returns `None` (not an empty/zeroed dict) when no shadow data is present in
the session, so the packager and the LLM prompt can omit the section
entirely rather than show a misleading all-zero comparison. The LLM prompt
gets a short explanatory note only when the section is present, clarifying
that the shadow engine never drove any live decision — it's comparison
data only, the active engine's own fields remain what actually happened.

This is the mechanism for validating a new engine (e.g. v3) against real
sessions before promoting it to the active `beat_tracker_engine` — run a
batch of sessions in shadow mode first, review `bpm_agreement_pct` /
`bpm_delta_median` trends across packaged buckets, then switch.

**2026-08-14: v2 shadow disabled pending v4.** `beat_tracker_shadow_engine`
served its purpose validating v3 against v2 (see `docs/adr/vj-system.md`'s
shadow-mode entries) — v3 is now the settled active engine, and running a
full second `BeatTracker.update()` pass every frame purely for a
comparison nobody's actively reviewing is wasted detector CPU. Turned off
by setting `config.toml`'s `[auto_vj] beat_tracker_shadow_engine` to
`""` (empty — the code's own default when the key is absent; no code
change needed, `AutoVJController.__init__` already skips constructing
`self._shadow_grid` when this is falsy). `bpm_shadow`/`confidence_shadow`/
`shadow_engine` fields and `shadow_engine_comparison` simply stop
appearing in new corpus rows/LLM payloads — every consumer already
handles their absence (`None`-guarded in `auto_vj.py`, omitted-section
handling here). **Re-enable by setting `beat_tracker_shadow_engine` back
to a tracker name (e.g. `"v3"`, run against a v4 candidate) when v4 work
starts** — this is the mechanism that exists for exactly that.

## Fake Essentia Reference BPM Removed (2026-08-14)

**Bug, not a design gap:** `package_training_set.py`'s `_build_detector_payload()`
built `essentia_bpm` from `float(live.get('bpm', 0.0) or 0.0)` — reading
the `bpm` field out of a `live_corpus` JSONL row and labeling it
"Essentia." But `auto_vj.py`'s `_build_live_training_row()` has an
explicit, dated comment: Spotify's Get Audio Features endpoints were
deprecated Nov 2024 and are permanently unavailable, so "live detector
signals are the only source" for `bpm` in that row — for every audio
source, always. There is a genuine `essentia.standard.RhythmExtractor2013()`
call in `spotify_controller.py` (`_extract_live_audio_features()`,
writing a real independent BPM under `stream_bpm`), but its only caller
was commented out (see "Live corpus capture moved to Auto VJ's per-beat
sequence writer" in that file) once this project's Top Strategy Finding
#1, "the wrong writer was tuned," landed — so that real Essentia data
has never actually reached the corpus this packager reads. Confirmed
empirically against an archived corpus bucket: live_corpus rows have
`bpm`/`bpm_confidence`/`bpm_shadow`/`mixer_bpm` but no `stream_bpm` or
any other Essentia-derived field.

Net effect: every `external_agreement` score and every "close to/deviated
from the Essentia BPM" per-song rationale line an LLM detector report
ever produced was the detector being compared against a copy of its own
output and presented as external validation. Discovered while doing an
independent v3/v2-shadow comparison by hand and asking why the LLM
report's per-song claims about Essentia didn't match anything actually
in the corpus.

**Fix:** removed the fabrication entirely (`_build_detector_payload`'s
`live_rows` parameter and the `live_by_key` lookup it built, the
`essentia_bpm`/`essentia_bpm_confidence`/`essentia_bpm_delta` per-song
fields, `essentia_available`/`essentia_summary` in the payload, and the
now-fully-dead `_build_essentia_summary()` function) rather than fixing
it forward — there was no real per-session Essentia data to correctly
attach in its place. The prompt's `essentia_note` already had a designed
"no data" fallback path (`external_agreement` scored `null`) that existed
but was never actually reached because of the bug; it's now unconditional.
No test in `tests/test_package_training_set.py` asserted on the buggy
behavior (verified before removing), so nothing needed updating there.

**Real independent BPM is not entirely absent from the system** —
dj-mixer-01's `mixer_bpm` field (already captured in every live_corpus
row, already honestly named, sourced from `vj_api.get_bpm(exclude='auto_vj')`)
is genuine ground truth for dj-mixer-sourced sessions. It was never wired
into `external_agreement` scoring at all (this bug used a different,
fake field instead) — wiring it in for dj-mixer sessions specifically
would be a legitimate follow-up, not implemented here since it wasn't
what was asked.

## `meta:||` Fake Per-Song Entry (2026-08-14)

Same day, next packaged bucket. `_song_key()` falls back to
`f'meta:{title}|{artist}|{album}'` when a sequence-corpus row has no
`track_id`. A boundary/transition row with no `track_id` **and** no
`title`/`artist` either — one frame captured right at a track change,
before now-playing metadata has populated yet — produces the literal
key `"meta:||"`. `_build_detector_payload()` grouped it like any other
song and reported it to the LLM as a real one-row track; it showed up
verbatim as `### meta:||` in a real `detector_score.md` ("Single frame
track; perfect lock coverage and confidence").

**Fix:** skip song-groups whose key is the `meta:` fallback with both
`title` and `artist` empty — excluded from `per_song` and `song_count`
(previously `song_count` counted raw `songs` dict entries, including
this phantom one, so it could disagree with `len(per_song)`; now both
come from the same post-filter count). A new `skipped_unidentified_rows`
payload field records how many rows were excluded this way, so the
exclusion is visible in the payload rather than silently vanishing.
Regression test: `test_build_detector_payload_skips_fully_unidentified_rows`.

## LLM Prompt: Real BPM Ground Truth + Dynamic-Set Flexibility (2026-08-14, later still)

Owner reviewed the `90m-house-deep-classic-peak/a` reports (the recommender
report's own rationale flagged "Detected BPM frequently outside the active
profile's hint range") and asked for two prompt improvements before the
next session: enlighten the LLM about the actual per-profile BPM
expectations it's judging against, and give it a way to distinguish real
detector/recommender flux from expected DJ-mix/mashup content.

**1. Full BPM ground truth added.** `_load_profile_expected_values()`
previously read only `spectral_centroid_mu`/`zcr_mu`/`onset_density_mu`
from `unicornviz.audio.profiles.PROFILES` — no BPM field at all. The LLM
was judging `hint_integration` ("is the active profile's BPM range
well-aligned with detected BPM?") with zero visibility into what that
range actually is, inferring it purely from `switch_history` context.
Now also reads `bpm_hint_min`/`bpm_hint_max` (the owner-dialed real
expectation) and `bpm_prior_mu`/`bpm_prior_sigma` (what the recommender's
own `tempo_fit` term scores against internally) for every profile that
defines them, rendered in `_format_profile_expected_values_block()` as
`bpm_hint=118-126, bpm_mu=122.0(σ=0.051)` alongside the existing spectral
line. Part 4's tuning-recommendations section gained a matching
`tempo_fit` row in its "each fit metric is a Gaussian match" list, and an
explicit instruction to use the new fields as `hint_integration`'s ground
truth.

**2. Dynamic-set flexibility guidance added.** The prompt had no concept
of a DJ mix, mashup, blend, or VIP/bootleg edit — a track legitimately
spanning multiple tempos or genres (the correct, intended content for
that kind of track) risked being scored identically to a standard
single-song, single-tempo track drifting or misclassifying. New guidance
paragraph, placed once up front and referenced from both the detector's
`tempo_plausibility` dimension and the recommender's whole dimension
list: use each song's title/display string as the signal (words like
"Mashup", "Blend", "Bootleg", "VIP Mix", "Edit" in a DJ-edit sense, or a
title joining two songs/artists with "vs"/"x"/"+"/"/"), and for tracks
matching those patterns, do not penalize `tempo_plausibility` (detector)
or `profile_accuracy`/`switch_timing`/`hint_integration`/
`mismatch_management` (recommender) for changes tracking a real,
audible shift in the underlying music. Reserve those penalties for
standard tracks where a change has no such justification. Told to say so
in the rationale rather than guess, when genuinely uncertain.

Both changes are prompt/context additions only — no scoring rubric
dimension was added, removed, or reweighted, and no payload field
computation changed (only what's *included* in the LLM-facing text).
`score_existing_buckets.py` needed no separate update: it dynamically
loads `package_training_set.py` via `importlib` and calls its
`_score_detector_with_llm`/`_build_combined_prompt` directly, so both
pick up the same change automatically.

**Verified:** 4 new tests in `tests/test_package_training_set.py` —
`test_load_profile_expected_values_includes_bpm_fields`,
`test_format_profile_expected_values_block_renders_bpm_fields_when_present`,
`test_format_profile_expected_values_block_omits_bpm_fields_when_absent`,
`test_build_combined_prompt_includes_dynamic_set_flexibility_guidance` —
plus all 85 pre-existing tests in that file still green (no prompt-text
regression). `training-kit-01` version `0.15.11 → 0.16.0`.

## LLM Prompt: Fourth Constant Category — BPM-Value Accept/Reject Gating (2026-08-14, later still again)

Same night, immediately after auto-vj-01 promoted its entire BPM-value
accept/reject gate stack (10 constants — `_V2_STARTUP_CONFIDENCE`,
`_V2_LARGE_JUMP_CONFIDENCE`, `_V2_MAX_BPM_STEP`,
`_V2_ANALYSIS_REGION_CONFIDENCE_MIN`, etc. — see `docs/adr/vj-system.md`
"BPM-Value Accept/Reject Gate Stack") from bare `cfg.get()` literals to
named module constants, directly implicated in a real carry-over incident
(BPM frozen across a track change). These were invisible to
`_DETECTOR_CONSTANT_DEFAULTS` and therefore to the LLM prompt entirely,
despite governing the single most consequential detector question a
session can raise: does the published BPM value actually update at all.

Added all ten to `_DETECTOR_CONSTANT_DEFAULTS`, and a fourth category
paragraph to `_build_combined_prompt()`'s existing three-category
breakdown (tempo VALUE search / lock STATE gating / phase-lock CONFIDENCE
smoothing — see the 2026-08-10 entry above for why that separation
exists at all): "BPM-value ACCEPT/REJECT gating," explaining these gate
whether a freshly-computed candidate is accepted as the new BPM at all,
keyed on raw `acf_confidence` and never the published confidence blend —
and pointing the LLM at `mismatch_pct`/`switch_history` around a
`track_id`/title change as the most direct evidence to check for this
category specifically.

**Verified:** 1 new test,
`test_build_combined_prompt_includes_bpm_value_accept_reject_gate_category`,
plus the full existing suite green. `training-kit-01` version
`0.16.0 → 0.16.1`.

---

## Director Placement Scoring (2026-09-03)

**Decision: replace the saturated "Director Activity" rating's implicit
quality signal with a new, separate "Director Placement" metric that scores
*where* director events land against the audio, not how many fired.**

Owner request, relayed via the auto-vj strategist seat: "is he landing each
scene correctly every single time" — full spec in
`docs/planning/director-placement-scoring-2026-09-03.md`. Event *counts*
(mode transitions, drop fires, impact fires) were already tracked under
`## Director Activity` / `Director quality: n/5`, but that rating only ever
measured activity volume — a director that fires constantly and a director
that fires exactly on every meaningful cue score identically. Placement
closes that gap: for each event, it compares a pre/post window around the
event (`bar_s = 240/bpm`) against a chance baseline (5 random on-beat
samples per event, same track, ≥8 bars in, fixed seed) and reports
**lift-over-chance**, not raw hit rate — a metric can look good in isolation
and still be no better than chance.

New module `drop-ins/training-kit-01/tools/director_placement.py` (pure
numpy/stdlib, no auto_vj.py import — kept independent per this project's
drop-in independence rules) implements this against a hand-built prototype
that is the spec's own normative reference for window/on-beat/phrase/
chance-baseline definitions; scores are only comparable over time if those
definitions never drift. It's scoring on `sequence-replay-*.jsonl` /
`sequence-corpus-*.jsonl` rows the packager already writes — no new corpus
field, no `ANALYSIS_VERSION`-style bump needed on the training-kit-01 side.

**Two real bugs found and fixed before this shipped** (both via direct
real-data inspection on `training-house-01/027`, not just synthetic tests):
`bars_since_phase_entry` is unconditionally `0` on the `mode_transition` row
itself (the new phase has just begun), so any metric needing the outgoing
phase's dwell time must look up the last heartbeat row strictly before the
transition's `capture_time` and read *that* row's `vj_mode` /
`bars_since_phase_entry` instead. This bug produced a vacuous 100%/0%/0%
`dwell_sanity` split on real data before the fix (genuinely varied
84.8/10.4/4.8 after). The same bug secondarily contaminated
`phrase_boundary_director_notion`, which originally pooled
`drops + impacts + transitions` — since transitions always trivially read
"at a boundary," their 239/280-row share of the pool inflated the metric
toward ~100%; fixed by restricting that specific metric to `drops + impacts`
only.

**Packager integration** (`package_training_set.py`): a new
`## Director Placement` scorecard section (counts, rate vs. chance, lift,
placement rating) plus `director_placement.json` written into the bucket;
the `## Ratings` section's old `Director quality: n/5` line is now
`Director activity: n/5` (the count-based rating it always was) with a new
adjacent `Director placement: n/5` line; the LLM payload's
`stats['director_placement']` carries the full metrics dict plus
`placement_score`/`placement_rating`, and the PART 3 director prompt now
instructs the LLM to cite those figures as primary evidence for placement
questions rather than recompute them from raw fields.

**Batch validation:** run over all 67 buckets named in the spec's
deliverable 4 (bake-1 v2 baselines, bake-3 Cell C v3, bake-4 E/F v3, the 38
final-batch buckets, live favorites/004) — zero scoring errors. Independent
leverage check: re-pooling this tool's own per-bucket output by genre family
reproduced the strategist's own prototype pass's real-rate numbers exactly
on all 49 family × metric values (chance-baseline percentages differ by 0-3
points, expected sampling variance between two independent RNG call orders
sampling the same null). Full report:
`drop-ins/training-kit-01/tools/baselines/director_placement_batch-2026-09-03.md`.
Finding worth flagging: placement does **not** track the v2→v3 tempo-
accuracy verdict — some lists read lower under v3 than v2's baseline. This
is placement correctly measuring a different axis (landing scenes) than the
detector's tempo work, not a regression signal on v3.

**Explicit scope boundary, per the owner's own instruction relayed through
the strategist seat:** this commit is the instrument only. "Do not touch the
director itself — this is the instrument; tuning follows the table." No
`auto_vj.py` change, no `_DIRECTOR_VERSION` bump, no
`_VJ_WEIGHTS_DOC_VERSION` bump — nothing here changes director *behavior*,
only how an existing corpus is *scored* after the fact. Five tuning
experiments (E1-E5) are pre-registered in the spec for a later phase once
this lands.

**Verified:** 8 new tests in `tests/test_director_placement.py`, including a
dedicated regression test for the `bars_since_phase_entry` bug
(`test_dwell_sanity_reads_the_outgoing_phase_not_the_incoming_one`); full
existing suite green (164 → 172 passed, no regressions).
`training-kit-01` version `0.40.1 → 0.41.0`.

---

## Packaging, Payload and Promotion Hardening (2026-12-05)

Audit 2026-11-25 (training-kit P2s), landed in training-kit 0.42.17.

- **Packaging workflow (P2-1/P2-3):** live and sequence corpora are paired by
  session stamp; corpora of other sessions stay in the corpus dir and are
  listed; a stamped pair that does not match is refused, never mixed. Notes
  are prompted before any move; all moves are planned and checked for
  collisions first, and a colliding plan is refused with nothing moved.
- **Bucket format 2:** every new bucket carries `packaging-manifest.json`
  (`format_version` 2; status planned, moved, complete, or failed with the
  error and the moves made). Buckets without it are format 1 and are never
  rewritten.
- **LLM payload (P2-4/P2-5/P2-6):** `live_corpus_snapshot` drops
  `track_genre`, matching the 2026-08-11 "no genre tag" rule. The three
  per-term weights in PART 2 come from the resolved weight dict. Each
  constants block carries a source note (recorded by this session / code
  defaults at packaging time with the mood preset used / OFFLINE FALLBACK,
  which also logs a WARNING). Values a session records under
  `effective_constants` override code defaults. The director's live read is
  pinned to the session's most-used mood preset. Rubric, provider order and
  model ids are unchanged.
- **Payload constant coverage (auto-vj rc.160 sync):**
  `_DETECTOR_CONSTANT_DEFAULTS` gains 29 `beat_grid.py` constants (including
  the tuple `_V3_FOLD_SUSPECT_RATIOS`); `_DIRECTOR_CONSTANT_DEFAULTS` gains 10
  `profile_auto_reco_*` decider keys. `_load_live_director_constants()` reads
  keys set in `__init__` from their config-read defaults, so every listed key
  resolves live.
- **Train to promote (P2-9):** `promote_weights.py` accepts only
  `_DEFAULT_RECO_WEIGHTS` names with finite values; `train_weights.py` output
  (audio-feature keys) is not promotable as-is. A ridge fit needs at least one
  row per coefficient and skips non-finite rows.
- **Training daemon (P2-2):** on Ctrl+C or SIGTERM the daemon stops the app,
  waits up to 30 s, then packages; it no longer packages under a running app.
- **Session-recorded constants (P2-6 completion, auto-vj rc.161,
  2026-12-05):** the version-stamped sequence row now carries
  `effective_constants`, read from the live objects when that row is
  written: `detector` (every `_V2_*`/`_V3_*`/`_TACTUS_*` and
  `_MIN_PROFILE_PRIOR_SIGMA` constant of the running tracker's module, each
  replaced by the tracker's own setting where it keeps one, plus the two
  `_BPM_LOCK_*` thresholds and `env_source`), `director` (the packager's
  director names, read from the controller for the active mood) and
  `recommender_weights` (the loaded weights, promoted file included). The
  packager therefore reports "recorded by this session" for sessions from
  rc.161 on; older sessions keep the code-default note. Read-only: no
  values change and the detector digests are unchanged. A director key
  added to `_DIRECTOR_CONSTANT_DEFAULTS` must also be added to
  `drop-ins/auto-vj-01/effective_constants.py` `DIRECTOR_KEYS`
  (`tests/test_w5_effective_constants.py` fails until it is); detector
  constants are found by name and need no list.

## Superseded Decisions

| Date | Decision | Reason for reverting |
| ---- | -------- | -------------------- |
| 2026-06-20 | `spotifyd` as Spotify receiver in daemon | No crossfade/automix; replaced with Spotify desktop app same session |
| 2026-06-20 | `beat_index >= 0` as lock coverage metric | `beat_index` property does not exist in v2 tracker; always returned -1 |
| 2026-06-20 | `tactus_preference_ratio = 0.42` globally | Caused 0.75× fold (120→90 BPM) for house; BPM median fell from 122 to 98 |
| 2026-06-20 | Detector stability thresholds `[15, 40, 80, 150]` churn/hr | All real sessions exceeded 150/hr; replaced with `[150, 350, 650, 1000]` |
| 2026-06-20 | `spotify_playlist_name` in every corpus row | Per-row overhead for one-time data; replaced with single `playlist_context` entry in autovj decision log |

---

## Open Questions

- No real independent BPM source is wired into `external_agreement` scoring — it
  scores null unconditionally (see "Fake Essentia Reference BPM Removed,"
  2026-08-14). Wiring dj-mixer-01's `mixer_bpm` in for dj-mixer sessions would be
  a legitimate way to give this dimension something real to score.
- `bpm_locked` field in live corpus rows is not yet set (would require auto_vj.py change to populate from Schmidt trigger state).
- Per-profile `tactus_preference_ratio` override in AudioProfile (avoids global config pollution).
- Automated 50-session genre sweep: pending manual baseline confirmation for house + chillstep.
