---
applyTo: "**"
---

# Unicorn Viz — Agent & Coding Standards

This file governs all AI-assisted development on `unicorn-viz`.
Read it in full before writing or reviewing any code.

---

## Project Identity

**unicorn-viz** is a Linux demoscene visualizer written in Python 3.11+.
It renders fullscreen OpenGL 3.3 core effects via `moderngl`, captures live
audio from PipeWire/ALSA via `sounddevice`, supports MIDI control via
`python-rtmidi`, and displays authentic CP437 ANSI art from the BBS artscene.

Platform priority (corrected 2026-08-07): **Linux first, Windows second,
macOS third** — with one useful distinction. Linux (Fedora / Arch, Wayland,
PipeWire) is the **owner's platform**: where it is built, run, and performed
on, and where it must always work best. Windows is the **primary end-user
target**: most people who install this will be on it, so it stays a
first-class supported platform even though it is not where the project
lives. Notably **no paid competitor ships on Linux at all**, which makes the
Linux-first stance a position rather than a compromise. Windows: still check
behavior for fonts, DPI, subprocess, signals, and paths, and prefer bundled
assets over system paths (see `unicornviz/fonts.py` and
`docs/audits/2026-08-03-windows-platform-report.md`) — it just no longer
outranks Linux when the two conflict. macOS is planned post-1.0; mobile
after that. Secondary: any POSIX system running X11 + ALSA.

---

## Repository Layout

```
unicornviz/          Python package (all source code)
  effects/           One .py file per visual effect (auto-discovered)
  audio/             PCM capture + FFT/beat analysis pipeline
  ansi/              ANSI art parser, CP437 font, GL texture builder
  app.py             Main loop
  config.py          TOML config loader
  hotkeys.py         Keyboard + MIDI → action dispatch
  midi.py            python-rtmidi wrapper
  overlays.py        On-screen HUD
  playlist.py        Effect sequencer
assets/
  ansi/              Generated demo .ANS files
  ansi/acid/         Downloaded ACiD Productions .ANS files (16colo.rs)
  fonts/             ui-font.ttf (bundled UI font — always the first
                     candidate, see unicornviz/fonts.py), font8x16.bin
                     (CP437 8×16 VGA atlas), font8x8.bin (8×8 fallback)
docs/                User guide, developer guide, config reference
tools/               Standalone helper scripts (not part of the package)
config.toml          Runtime configuration
requirements.txt     Pinned Python dependencies
```

---

## Language & Runtime Standards

- **Python 3.11+** — use `tomllib` (stdlib), `match`/`case` where appropriate.
- `from __future__ import annotations` at the top of every module.
- Type annotations on all public functions and class attributes.
- No `from x import *` except inside `__init__.py` re-exports.
- No `global` state; use instance attributes or class attributes.
- Prefer dataclasses / `__slots__` for data-only types.

---

## Code Style

- **PEP 8** + **Black** default line length (88 chars).
- Single quotes for strings unless the string contains a single quote.
- f-strings for string interpolation; no `%` or `.format()`.
- Constants: `UPPER_SNAKE_CASE` at module level.
- Private attributes/methods: single leading underscore (`_name`).
- Protected/internal API: prefix with `_`; double-underscore only for true
  name-mangling needs (rare).
- Avoid `noqa` suppression comments unless genuinely unavoidable; explain why.

---

## Docstring Standards

Every module, public class, and public function must have a docstring.

**Module docstring:** Explain *what* the module does, *why* it exists, and
list any important non-obvious behaviour.  Include usage examples for library
modules.

**Class docstring:** Describe the class responsibility, its lifecycle, and any
thread-safety guarantees.

**Method/function docstring:** One-line summary, then (if needed) a
description of parameters, return value, and exceptions raised.  Do not
repeat the type annotations in the text.

**GLSL shaders embedded as string constants:** Add a brief comment block at
the top of the GLSL string naming its stage, what uniforms it expects, and
what it produces::

    """
    Vertex shader — transforms fullscreen quad vertices to clip space.
    Outputs v_uv in [0,1]² for use by the fragment shader.
    """

---

## Effect Conventions

Every effect must:

1. Live in a single file under `unicornviz/effects/`.
2. Subclass `BaseEffect` from `unicornviz.effects.base`.
3. Set `NAME` (required), `AUTHOR` (optional), `TAGS` (optional list).
4. Use `_init()` for GL resource allocation — **not** `__init__`.
5. Release every GL resource in `destroy()` (VAOs, VBOs, textures, programs).
6. Call `super().update(dt, audio)` at the start of any `update()` override
   so `self.time` is ticked.
7. Never hold a reference to GL objects outside the effect instance.
8. Declare all runtime-tweakable floats in `self.parameters` in `_init()`.

Effects must **not**:
- Do blocking I/O inside `render()` or `update()`.
- Import modules outside the stdlib or requirements.txt at the module level.
- Write to `stdout`/`stderr` directly — use `logging.getLogger(__name__)`.
- Assume a fixed viewport size; always read `self.width` / `self.height`.

---

## GLSL Conventions

```glsl
#version 330  // OpenGL 3.3 core — no ARB extensions

// Uniforms: camelCase with 'i' prefix (Shadertoy-compatible)
uniform float iTime;
uniform vec2  iResolution;
uniform float iBass;

// Vertex inputs: snake_case with 'in_' prefix
in vec2 in_vert;

// Varyings: snake_case with 'v_' prefix
out vec2 v_uv;

// Fragment output: always fragColor
out vec4 fragColor;

// Transform feedback varyings: 'out_' prefix
out vec2 out_pos;
```

- Use `double` precision only when required (e.g., deep Mandelbrot zoom).
- Keep fragment shaders under 150 lines; split complex scenes into helper
  functions with clear names.
- Name SDF functions with the `sd` prefix (`sdSphere`, `sdBox`, etc.).
- Name palette functions plainly (`palette`, `hsvToRgb`).

---

## Audio Reactivity Guidelines

| Signal      | Useful for                                          |
|-------------|-----------------------------------------------------|
| `audio.bass`   | Scale, bloom, camera shake, emission rate        |
| `audio.mid`    | Colour shift, secondary motion, morph blending   |
| `audio.treble` | Sparkle, high-frequency detail, colour temperature |
| `audio.beat`   | One-shot trigger: flash, explosion, camera cut   |
| `audio.fft`    | Per-band bar heights, frequency-mapped geometry  |
| `audio.waveform` | Oscilloscope, ribbon deformation              |

- Scale audio input with a coefficient and `clamp()` — raw values can exceed 1.
- Use exponential decay for beat signals: `beat = max(0, beat - dt * 4.0)`.
- Never block on audio in the render path.

---

## ANSi Art / CP437 Conventions

- Parser: `unicornviz.ansi.loader.ANSIParser` handles all escape sequences.
  Do not parse ANSI manually anywhere else in the codebase.
- Files are expected to be encoded in **IBM CP437** (not UTF-8).  Do not
  decode ANS bytes with Python's default codec.
- SAUCE records are optional; always handle their absence gracefully.
- Art wider than 80 columns is valid.  The viewer clips at the right edge
  without error.
- Downloaded art from 16colo.rs lives in `assets/ansi/acid/` and is committed
  to the repository.  Re-fetch with `tools/fetch_acid_ans.py` if missing.

## Help Icon Assets

- Help icons live in `assets/icons/help/76px/` and `assets/icons/help/152px/`.
- Use `76px` for windows below 3840 pixels wide and `152px` for 3840-wide or
  larger displays.
- Load the source PNGs directly and do not vertically flip or resample them in
  code; the authored orientation is already correct.
- The login/logout rail item is stateful and should switch between
  `login.png` and `logout.png` based on auth state.

---

## MIDI Conventions

- `MidiManager` is optional; the app starts and runs normally when
  `python-rtmidi` is not installed or no MIDI device is present.
- The callback fires on the `rtmidi` internal thread.  Only append to a queue
  or write through a lock — never touch `moderngl` objects from the callback.
- CC→parameter mapping lives in `MidiManager._cc_map` (mutable dict).
- Note→action mapping lives in `MidiManager._note_map` (mutable dict).

---

## Security

- Never construct shell commands from user-supplied strings.
- Never `eval()` or `exec()` config values.
- File paths from config are resolved with `pathlib.Path` and must stay within
  the project root or explicitly whitelisted directories.
- Network access is limited to `tools/fetch_acid_ans.py` (download script).
  The main application does **not** make network requests at runtime.
- Do not log MIDI note data at INFO level or above (may contain sensitive
  controller identifiers).

## Security Findings (bandit / pip-audit)

- **Never automatically remediate bandit or pip-audit findings** without
  explicit owner instruction.  When findings are present, report them clearly
  (tool name, finding ID, file/line, severity, brief description) and stop.
- Do not add `# nosec` annotations, upgrade packages, or refactor code to
  suppress a finding until the owner has reviewed it and explicitly approved
  the remediation approach.
- If a finding is a false positive, say so and explain why — do not silently
  annotate it away.
- For `pip-audit` CVEs, report the affected package, CVE ID, fixed version, and
  whether upgrading it would break any pinned constraints in `requirements.txt`.
  Let the owner decide whether and when to upgrade.

## Spotify Web API Rules

- Refer to Spotify's OpenAPI spec for endpoint paths, parameters, and field
  names; do not guess Spotify endpoint shapes.
- Use Authorization Code with PKCE for local/user-specific Spotify data.
  Do not use the deprecated Implicit Grant flow.
- For local development, use loopback redirect URIs on `http://127.0.0.1`.
  Do not use `http://localhost` or wildcard redirect URIs.
- Request only the minimum scopes needed for the feature being implemented.
- Never store or expose the Spotify Client Secret in client-side/runtime code.
  The local Unicorn Viz runtime should prefer PKCE and operate on Client ID
  only.
- Store Spotify tokens securely in ignored local runtime files and implement
  refresh logic so auth does not silently expire.
- Respect Spotify rate limits: handle HTTP 429, honor `Retry-After`, and use
  exponential backoff instead of tight retry loops.
- Avoid deprecated Spotify endpoints; prefer current playlist/item/library
  endpoints.
- Handle documented Spotify HTTP errors and surface meaningful operator-facing
  feedback.
- Do not cache Spotify content beyond immediate runtime needs, and do not use
  Spotify API data/content to train machine learning models.

---

## Performance Constraints

- Main loop budget: **16.67 ms** per frame (60 fps).
- `render()` must not allocate Python objects in the hot path.  Pre-allocate
  numpy arrays in `_init()` and reuse them.
- `update()` may do lightweight numpy work but not FFT (that happens in the
  audio thread).
- If a shader takes > 8 ms on a GTX 1060 in a 1080p window, it is too heavy.
  Reduce complexity or add a resolution divisor parameter.

---

## Commit & Branch Conventions

- Branch names: `feature/<name>`, `fix/<name>`, `docs/<name>`; agent seats work
  on `seat/<name>` in their own worktree (`tools/seat_worktree.sh <name>`, see
  the developer guide's "Seat Worktrees") and land with
  `git push origin HEAD:master`.  The shared main checkout stays on `master`
  and only pulls -- it is where the app runs.
- Commit messages: imperative mood, 72-char subject, blank line before body.
  - ✅ `Add Raymarcher effect with fog and audio-reactive shockwave`
  - ❌ `Added raymarcher, fixed some stuff`
- Never commit `*.pyc`, `__pycache__/`, `.venv/`, `.DS_Store`, `notes.txt`, or `todo.txt`.
- Screenshots (`unicornviz_*.png`) are gitignored; don't commit them.
- Commit & push after each substantial change; avoid large monolithic commits.

## Seat Worktrees (one checkout per agent)

Pre-commit stashes every *unstaged* change in the tree it runs in.  With
several agent seats sharing one checkout those stashes collide and edits
vanish mid-commit (it cost three commits, a reverted `config.toml` under a
live app and two collided live runs in one afternoon).  So each seat gets
its own git worktree:

- A seat works in `~/Repos/unicorn-viz-seats/<name>` on branch
  `seat/<name>`, created by `tools/seat_worktree.sh <name>` (idempotent;
  it runs `git fetch origin` and may clone a drop-in that has no local
  store; `--list` shows them).  `.venv` and the Claude memory dir are
  symlinked in, so hooks, tests and memory behave exactly as before.
- **The shared main checkout (`~/Repos/unicorn-viz`) stays on `master` and
  only ever `git pull --ff-only`s.**  The app runs there (`runtime/`,
  `logs/`, the mixer and media stores).  A seat must not edit, stage, stash
  or commit files there.
- Landing: commit on `seat/<name>`, run the hooks there, then
  `git push origin HEAD:master`.  If the push is rejected as non-fast-forward:
  `git fetch origin && git merge origin/master` (a merge commit is fine),
  rerun the tests, push again.  Never rebase, cherry-pick or force.
- Drop-ins follow the same order as before, from inside the seat: commit
  and push in `drop-ins/<x>` first, then the submodule pointer bump on the
  seat branch, then land as above.
- Never `git worktree remove` / `git worktree prune` another seat's tree and
  never pop, apply or drop another seat's stash.  Report a stray stash or
  worktree to the owner instead.
- A session that is still running in the main checkout (not yet moved to
  its seat) remains exposed to the stash hazard.  Say so when it bites
  rather than retrying blind; recover from `~/.cache/pre-commit/patch*`.

## Versioning & Release Standards

The project follows **Semantic Versioning 2.0.0** (`MAJOR.MINOR.PATCH`).  The
**core package and every drop-in are versioned independently** — each ships its
own version and moves at its own pace.

**Alpha stage (current).** Every component stays in the `0.MINOR.PATCH` range
until its **first feature-complete, validated release, which is `1.0.0`**.  While
a component is `0.x` its API/config is considered unstable.

**Bump rules.**
- Pre-1.0 (alpha): **never bump MAJOR** (stays `0`).  A user-facing feature bumps
  **MINOR** (and resets PATCH to 0); a fix/tweak bumps **PATCH**.
- 1.0+: **MAJOR** = incompatible API / behaviour / config change; **MINOR** =
  backward-compatible feature; **PATCH** = backward-compatible fix.
- Bump the touched component's version **in the same commit** as the user-facing
  change, and mention the new version in the commit message.

**Where the version lives (single source of truth per component).**
- Core: `unicornviz.__version__` in `unicornviz/__init__.py`.
- Each drop-in: `__version__` in its primary module (e.g. the controller), and
  echoed in the drop-in `README.md` status/version header.

**Changelog.** Each component keeps a short, newest-first **Changelog** section in
its `README.md` — one line per version.  Keep it lightweight during alpha; every
MINOR/PATCH bump adds a line.  Do not restate git history; capture the
user-visible change.

**Agent duties.** When landing a user-facing change to a component, bump that
component's version per the rules above, add the changelog line, and keep the
README header in sync.  Purely internal refactors, tests, or docs need no bump.

## Analyzer Versioning (track analysis)

Analyzed tracks record the analyzer that produced them
(`analysis_version` in the track store, from `deck.ANALYSIS_VERSION` in
`drop-ins/dj-mixer-01/`).  Without it a library analyzed by an older build is
indistinguishable from a current one, and stale results are silently trusted.

**Agents must bump `ANALYSIS_VERSION` in the same commit** as any change that
would make a previously-analyzed track's stored results different, including:

- a new or changed **detector** — BPM, key, onset/silence bounds, structural
  cue detection, or the beat-grid/downbeat derivation;
- a change to **what auto-cue writes** — cue placement, the load-in cue, the
  structural cap, provenance flags;
- a change to **what auto-loop writes** — loop length, which cue points get
  loops, the stem mask defaults;
- a **new field** that downstream code expects analysis to have produced.

Do **not** bump it for changes that cannot alter the numbers: refactors,
renames, logging, UI, tests, or docs.

When bumping, add a one-line entry to the constant's comment block saying what
changed and at which drop-in version, so the history explains why a given
library reads as stale.  Never re-analyze a user's library automatically — old
results still play; surface the stale count and let the owner decide.

## Regression Test Discipline

- Any commit that changes runtime behavior must include corresponding updates to
  regression tests in the same task when practical (add or adjust tests to
  encode the intended behavior).
- Before committing, agents should run the most relevant regression tests for
  touched areas (for example hotkeys/overlays/audio) and report the exact
  failing tests if any fail.
- If any regression test fails at any point, the agent must immediately report
  it to the user with file/test names and stop claiming success until resolved
  or explicitly deferred by the user.
- Do not silently proceed past known red tests; unresolved failures must be
  called out in commit notes and user updates.
- **Never implement production code solely to make pre-existing failing tests
  pass.** If the agent encounters tests it did not write and does not fully
  understand, it must stop, report the failing test names and file paths to the
  user, and wait for explicit instruction before touching either the tests or
  the code they exercise. Guessing at an implementation to clear a red test is
  strictly forbidden — the tests may represent a planned API, a work-in-progress
  contract, or a deliberate design decision from another contributor that the
  agent has no context for.

## Git Hook Discipline

- When git hooks (for example pre-commit hooks) emit warnings or errors, agents
  must treat them as immediate action items: address the findings, rerun hooks,
  and only then proceed to push.
- Do not push with known unresolved hook warnings/errors unless the owner
  explicitly approves a defer for that specific warning/error set.
- `--no-verify` is never an agent's call.  It needs the owner's explicit word
  for that specific commit; an approval given once does not carry over.
- Run hooks only inside your own seat worktree (see "Seat Worktrees").  A
  hook run in a tree another seat is also editing stashes their unstaged
  work; if a hook reports a stash conflict or "reverted" edits, stop and
  report instead of re-running.

## Git History Safety (Hard Stop)

- Agents must **never** intentionally detach `HEAD`.
- Agents must **never** do work while in detached `HEAD` state.
- Agents must **never** run `git rebase`.
- Agents must **never** run `git cherry-pick`.
- Agents must **never** run any force-push variant (`git push --force`,
  `git push --force-with-lease`, or equivalent).
- Agents must **never** rewrite branch history in any repository (main repo or
  drop-in submodule repos).
- Agents must **never** remove or prune another seat's worktree, check out a
  different branch in the shared main checkout, or pop/apply/drop a stash
  they did not create.
- If an operation would require any of the above, the agent must stop
  immediately and report:
  1. the exact conflict/blocker,
  2. the impacted repository and branch,
  3. the safe non-history-rewrite options,
  then wait for explicit user instruction before taking further git action.

---

## Documentation SOP

- Canonical user/developer documentation lives under `docs/`.
- Root-level markdown files are reserved for top-level project entry docs only
  (for example `README.md`); planning/debug/audit files belong under
  `docs/planning/`, `docs/debug/`, `docs/audits/`, or `docs/archive/`.
- Every new or moved documentation file must be linked from at least one
  canonical index page (`docs/README.md`, `docs/drop-ins.md`, or a scoped
  section index).
- Complex drop-ins (for example controllers and automation subsystems) should
  keep structured docs in `drop-ins/<name>/docs/` with at least:
  `operations.md`, `configuration.md`, `integration.md`, and
  `troubleshooting.md`.
- Maintained docs should include a short metadata header block with:
  `Owner`, `Status`, and `Last updated`.
- Superseded docs must be marked clearly and moved to `docs/archive/` instead
  of remaining in active locations.
- When code or behavior changes, agents must update the relevant canonical
  docs in the same task whenever practical; avoid creating duplicate docs that
  restate existing guidance.

---

## Agent Autonomy — Tool Execution

The agent does **not** need to ask permission before:

- Running any GNU coreutils, shell utilities, or POSIX tools (grep, find, ls,
  awk, sed, cat, diff, wc, etc.)
- Running Python scripts, test suites, or one-off diagnostic commands
  (`python -m pytest`, `python -c "..."`, etc.)
- Reading files, listing directories, or inspecting git status/log/diff

Permission **is required** before any action that deletes, destroys, or
irreversibly overwrites data — including `rm`, `git reset --hard`, force-push,
`git stash drop`, `git worktree remove` / `prune`, `git branch -D`, dropping
tables, overwriting committed history, or any destructive shell invocation.

---

## What the Agent Should NOT Do

- Do not add error handling for situations that cannot occur (e.g., checking
  if a numpy array is None immediately after constructing it).
- Do not add type annotations to code you did not write or modify.
- Do not refactor working code unless the task explicitly asks for it.
- Do not add `print()` statements; use the `logging` module.
- Do not create helper utilities or abstractions for one-time operations.
- Do not suggest installing packages not already in `requirements.txt` without
  confirming with the user first.
- Do not generate or guess external URLs (16colo.rs pack names, etc.) — look
  them up via the fetch tools.
- Do not create new `.md` files for routine code-only changes (use code
  comments / docstrings instead), unless the user explicitly asks for
  documentation or the task is explicitly documentation governance.

---

## Preferred Libraries

| Purpose          | Library              | Notes                               |
|------------------|----------------------|-------------------------------------|
| OpenGL           | `moderngl`           | Version 5.x API                     |
| Window / input   | `pysdl2`             | SDL2 bindings — not pygame          |
| Numerics / FFT   | `numpy`              | scipy for signal processing if needed |
| Audio capture    | `sounddevice`        | WASAPI / PipeWire / ALSA            |
| MIDI             | `python-rtmidi`      | Optional; guard with try/except     |
| Images           | `Pillow`             | Screenshots only                    |
| Config           | `tomllib`            | stdlib in Python 3.11+              |

Do **not** use: `pygame`, `tkinter`, `wx`, `pyglet`, `arcade`, `OpenGL.GL`
(PyOpenGL), or any GUI framework.

---

## config.toml Editing Policy

The owner makes their own edits to `config.toml` at any time.

- **Never modify or overwrite the user's existing `config.toml` settings without
  explicitly asking first.**
- Adding new commented-out sections (e.g., to document a new drop-in's options)
  **is permitted without asking**, as long as the addition is clearly commented
  and does not change any existing value.
- Removing, reordering, or changing any uncommented value always requires
  explicit user confirmation.

---

## Drop-In Source Policy

- Every drop-in under `drop-ins/` must live in its own dedicated GitHub
  repository.  New repositories start **private**; the owner decides when a
  drop-in goes public (27 did on 2026-10-15; the rest stay private).  Agents
  never change a repository's visibility on their own.
- The main `unicorn-viz` repository must track drop-ins as git submodules,
  one submodule per drop-in directory.
- Keep `unicornviz/` compatibility shims lightweight and point canonical
  implementations to the corresponding drop-in submodule paths.
- When adding a new drop-in, the agent should automatically create a new
  private GitHub repository for it (the owner can make it public later) and wire it into `drop-ins/` as a submodule.
- When modifying a drop-in, the agent must commit and push changes in the
  drop-in's own repository first, then commit and push the updated submodule
  pointer in the main `unicorn-viz` repository (from the seat worktree, landed
  with `git push origin HEAD:master`; see "Seat Worktrees").
- **Every drop-in that introduces hotkeys must add its control lines to its
  `HELP_ENTRIES`** (discovered by core's `discover_dropin_help_entries` and
  merged into `unicornviz/overlays.py`'s `CORE_HELP_SECTIONS` /
  `register_help_entries`) so they appear in the `H` help overlay
  automatically.  This is the single source of truth for all key bindings;
  do not document keys anywhere else (no separate README sections, no
  docstrings listing keys).

---

## Drop-In Independence Rules

The `unicornviz/` core package must **never hard-depend** on any drop-in.
Every reference to drop-in code must follow this SOP:

1. **All drop-in symbols must be loaded via `load_dropin_symbol()`** in
   `unicornviz/dropins.py` — never via a direct import.
2. **Every `load_dropin_symbol()` call must be wrapped in `try/except`** with
   a graceful `None` or fallback value so the app starts cleanly when the
   drop-in submodule is absent.
3. **The fallback path must be fully functional** — missing a drop-in must
   degrade gracefully (e.g., feature disabled, null controller used), never
   crash or raise at startup.
4. When adding a new optional drop-in integration to core, follow the existing
   pattern in `app.py`: a private loader function `_load_<name>_class()` that
   raises on missing file, called inside a `try/except` block that sets the
   attribute to `None` on failure.
5. After making any change to the core–drop-in boundary, verify independence by
   confirming all three load sites (`multi-head-01`, `webcam-01`,
   `streaming-01`) still have `try/except` guards and no new bare imports of
   drop-in paths have been introduced.

---

## Public Runtime Surface Rules

Runtime-facing code must use the project's public control surfaces instead of
reaching into unrelated modules' private fields.

1. **Drop-ins and system controllers must prefer `app.vj_api` first.**
  If a controller needs app/runtime functionality, add a small capability to
  `VJApi` before touching `app._private` state directly.
2. **Core cross-module callers should prefer public `App` / `Overlays` methods
  and properties over direct underscore access.**
  Example: `HotkeyHandler` should call an `App` wrapper such as
  `apply_random_zoom()` or `request_exit()` instead of mutating
  `app._zoom_randomized` or `app._running` itself.
3. **`# noqa: SLF001` is owner-module-only.**
  It is acceptable inside the modules that intentionally own the runtime state
  (`unicornviz/app.py`, `unicornviz/vj_api.py`, and equivalent low-level
  owner modules), but should not appear in live drop-in code or in unrelated
  runtime callers when a public surface can reasonably be added.
4. **When a new runtime behavior needs private state in more than one place,
  stop and promote that behavior to a public shim.**
  Prefer a thin method/property on `App`, `VJApi`, or `Overlays` over copying
  underscore-field access to multiple call sites.
5. **Pre-release policy:** live runtime code under `drop-ins/` and
  cross-module callers under `unicornviz/` should be kept free of direct
  `app._...` / `_app._...` access except in the owner modules that define the
  canonical state.

This rule exists to keep drop-ins independently testable, reduce coupling, and
let the runtime surface stabilize before v1.0.

---

## Effect Randomization Requirements

Every visual effect must produce a **visually distinct appearance each time it
becomes active** (on first load and on every scene transition back to it).
`audio_spectrum.py` and `system_monitor.py` are explicitly exempt.

**What `BaseEffect` already provides for free:**
- `self.seed` — unique per instance from `np.random.SeedSequence()`
- `self.rng` — `np.random.default_rng(self.seed)` — use this for all
  per-instance randomisation; do not call `random` or `np.random` directly.
- `self.time` — initialised to `rng.uniform(0.0, 10_000.0)` so purely
  time-driven shaders already start at a random phase.

**What effects must add themselves:**
- Any parameter that is visible at frame 0 and does not vary purely with
  `iTime` must be randomised in `_init()` using `self.rng`.  Examples:
  - Colour/palette offset (`palette`, `hue_shift`, `color_phase`)
  - Starting angle or rotation
  - Discrete mode / style selection
  - Intensity or density parameters with a meaningful visible range
- Media showcase effects (images, videos, textures) must start at a random
  index into their content list so the same asset is not always shown first.
- Simulation effects that build state over time (fire, water, particles) should
  seed their initial state with `self.rng` so runs never look identical at t=0.

**Rule of thumb:** if two runs of the effect, viewed side-by-side from frame 0,
are indistinguishable for the first several seconds, add startup randomisation.

---

## Session Review Logging

Session review logs are maintained in a separate training clone/repository,
not in this runtime repository.

---

## Architecture Decision Records (ADRs)

Two living ADR documents track the *why* behind key numeric values and design
choices.  **Agents must update the relevant ADR in the same commit whenever
they touch any of the listed triggers.**

### `docs/adr/vj-system.md` — beat detection & profile architecture

Update this file when changing:

- Any constant in `beat_grid.py`: `_V2_COHERENCE_WINDOW`, `_V2_PHASE_TOL`,
  `_BPM_LOCK_CONFIDENCE`, `_BPM_LOCK_RELEASE_CONFIDENCE`, `_SPOTIFYD_WARMUP_S`
  or any similar threshold / window size.
- `tactus_preference_ratio`, `tempo_hold_s`, `phase_tolerance`, or any other
  `[auto_vj]` BPM-detector key in `config.toml`.
- The `set_profile()` method in either tracker class (what the profile applies).
- Adding, removing, or changing any `AudioProfile` in `unicornviz/audio/profiles.py`
  (especially `bpm_prior_mu`, `bpm_prior_sigma`, `bpm_hint_min`, `bpm_hint_max`).
- The choice between BeatTracker v1 and v2 as the active engine.
- The Schmidt trigger gain / release thresholds in `auto_vj.py`.
- The distinction between audio profiles and VJ mood profiles, if the system changes.

### `docs/adr/training-model.md` — training pipeline & model tuning

Update this file when changing:

- `_BPM_LOCK_CONFIDENCE_FLOOR` in
  `drop-ins/training-kit-01/tools/package_training_set.py` (must stay
  in sync with Schmidt trigger thresholds in `auto_vj.py`).
- Any scorecard metric formula: `_score_lock_quality`, `_score_director_quality`,
  or the `beat_lock` coverage calculation.
- The LLM scoring pipeline: provider order, model IDs, prompt rubric, or
  JSON extraction logic in `_score_detector_with_llm`.
- The packaging workflow in
  `drop-ins/training-kit-01/tools/package_training_set.py`: what gets moved,
  naming conventions, or `--session-notes` / `--no-prompt` behaviour.
- The headless training daemon
  (`drop-ins/training-kit-01/tools/training_daemon.py`): infrastructure
  choices, audio routing, or session directory naming.
- The genre / audio profile protocol for training sessions.
- Baseline quality targets or the tuning protocol sequence.
- Any decision that is reverted — add a row to the Superseded Decisions table.

### ADR update format

When adding a new entry, append to the relevant section (or Superseded table).
Include the date, the specific value or decision, and the reason.  Do not
rewrite history — old decisions stay in the Superseded table with a reason.

---

## VJ Weights & Thresholds Documentation

`drop-ins/auto-vj-01/docs/weights-and-thresholds.md` is the single reference
for every tunable constant across the three VJ subsystems: the detector
(`beat_grid.py`), the director (`auto_vj.py` phrase clock/bias), and the
recommender (`auto_vj.py` `_profile_score()` and `unicornviz/audio/profiles.py`
per-profile `bpm_prior_sigma`/`spectral_centroid_mu`/etc.). It opens with a
glossary (prior, mu, sigma, floor, weight, term, threshold, bias, margin,
confidence, cooldown) before the tables so the vocabulary is fixed for
anyone consulting it, agent or human.

**This document must be kept up to date at all times and is independently
versioned from the drop-in's own `__version__`.** Its "Doc version" header
must always equal `_VJ_WEIGHTS_DOC_VERSION` in `auto_vj.py`.

**Agent duties — any commit that changes one of the following:**

- a weight in `_DEFAULT_RECO_WEIGHTS` (`auto_vj.py`),
- a detector constant in `beat_grid.py` (`_MIN_PROFILE_PRIOR_SIGMA`,
  `_V2_*`, the ACF/phase confidence-blend ratio, comb-filter harmonic
  weighting, tactus fold-down ratio, density-guard ratios, lock/release
  confidence thresholds),
- a director phrase-bias multiplier or threshold in `_phrase_bias()` /
  `_PHRASE_ROLE_BARS` / the `phrase_*` config defaults,
- a recommender decider threshold (`profile_auto_reco_*` config defaults,
  the fast-override force thresholds), or
- any profile's `bpm_prior_sigma`, `bpm_prior_mu`, or `spectral_centroid_mu`
  in `unicornviz/audio/profiles.py`,

must, in the same commit: (1) update the matching table/entry in
`weights-and-thresholds.md`, (2) increment `_VJ_WEIGHTS_DOC_VERSION` in
`auto_vj.py` by 1, (3) bump the doc's own "Doc version" header to match, and
(4) add a one-line Changelog entry to the doc. This mirrors the
`ANALYSIS_VERSION` discipline used for dj-mixer-01 track analysis — the goal
is the same: a stale reference is worse than no reference, because nothing
signals it went stale.

This is a documentation-sync obligation, not a design gate — it does not
require owner approval to change a weight or threshold value itself (that
already follows the normal change-review process for the code touched);
it only requires the doc and the version constant to move with the code.

**A second, separate sync obligation covers the LLM tuning-scoring
payload** (`drop-ins/training-kit-01/tools/package_training_set.py`) —
distinct from the human-facing doc above, but triggered by the same list
of changes. Found live, twice, before this rule existed:
`phrase_boundary_bonus_mult` and later `phrase_under_over_hold_mult` each
went stale in `_DIRECTOR_CONSTANT_DEFAULTS` (the LLM was told a value the
shipped code had already moved past, and dutifully "recommended" the
change that was already live). The detector and recommender dicts
(`_DETECTOR_CONSTANT_DEFAULTS`, `_RECO_WEIGHT_DEFAULTS`) already have a
live-read path (`_load_live_detector_constants()`,
`_load_live_reco_weights()`) that reads straight from `beat_grid.py`/
`auto_vj.py` at packaging time, so a stale *value* in those two dicts no
longer reaches the LLM — but the live-read loop only checks names already
listed in the fallback dict (`for name in _DETECTOR_CONSTANT_DEFAULTS`),
so a **new** constant that's never added to the dict at all is invisible
to the live reader too, live-read or not. `_DIRECTOR_CONSTANT_DEFAULTS`
now has the equivalent live-read path too
(`_load_live_director_constants()`, reading a bare `AutoVJController`
instance's `_apply_profile_settings()` output), closing the gap that let
`phrase_under_over_hold_mult` go stale a second time.

**Agent duties:** any commit that adds a *new* tunable constant matching
the trigger list above must, in the same commit, add it as a new key to
whichever of `_DETECTOR_CONSTANT_DEFAULTS` / `_DIRECTOR_CONSTANT_DEFAULTS`
/ `_RECO_WEIGHT_DEFAULTS` corresponds to its subsystem (any plausible
value — the live reader will supply the real one at packaging time when
auto-vj-01 is present; the literal here is only the offline fallback).
Skipping this means the LLM never sees the constant at all, not even a
stale reading of it. When the *value* of an existing constant changes,
keeping these three dicts' fallback values current is good hygiene (per
each dict's own "keep it plausible" comment) but is no longer load-bearing
for a live packaging run, since the live readers supply the real value
regardless of what the fallback says.

---

## Subsystem Versioning (Auto VJ: Detector / Director / Recommender)

The three VJ subsystems each carry their own independent semantic version,
distinct from both `auto_vj.py`'s drop-in-wide `__version__` (a release
counter for the whole package) and `_VJ_WEIGHTS_DOC_VERSION` above (a
doc-freshness counter for one reference document, shared across all three
subsystems). A subsystem version answers a narrower question: *what
behavioral state is this specific subsystem in*, independent of what else
shipped in the same drop-in release.

**The three constants, each with a comment at its origin point explaining
the scheme and pointing at its siblings:**

- `_DETECTOR_VERSION` (`beat_grid.py`, module level) — the detector's
  tuning state. **Not** the same axis as `ENGINE_VERSION` (a per-class
  constant marking which architecture generation — v1/v2/v3 — is active;
  `BeatTracker.ENGINE_VERSION` stays `'2.0.0'` across every tuning change).
  `_DETECTOR_VERSION` moves; `ENGINE_VERSION` doesn't, until a new engine
  generation ships.
- `_DIRECTOR_VERSION` (`auto_vj.py`, module level, near the recommender
  constants) — the director's phrase-bias tuning state.
- `_RECOMMENDER_VERSION` (`auto_vj.py`, module level, right above
  `_DEFAULT_RECO_WEIGHTS`) — the recommender's scoring-model state.

**Bump rules** — same Semantic Versioning 2.0.0 discipline as the
project-wide rules above (pre-1.0: never bump MAJOR; a user-facing/
behavioral change bumps MINOR; a small tweak bumps PATCH), applied per
subsystem instead of per drop-in:

- `_DETECTOR_VERSION` bumps on the same trigger list as
  `_VJ_WEIGHTS_DOC_VERSION`'s detector bullet (any `beat_grid.py` constant
  change that alters live behavior).
- `_DIRECTOR_VERSION` bumps on the same trigger list as
  `_VJ_WEIGHTS_DOC_VERSION`'s director bullet.
- `_RECOMMENDER_VERSION` bumps on the same trigger list as
  `_VJ_WEIGHTS_DOC_VERSION`'s recommender bullet, **and also** on a
  structural change to a term's own computation (e.g. fixing a term that
  was silently dead) or on retiring/adding a term — changes that alter what
  the composite score means even when no weight value changes.

**Relationship to `_VJ_WEIGHTS_DOC_VERSION`:** every trigger that bumps a
subsystem version also bumps `_VJ_WEIGHTS_DOC_VERSION` (they share the same
underlying trigger list) — but not every `_VJ_WEIGHTS_DOC_VERSION` bump
necessarily needs to move all three subsystem versions; only the subsystem
actually touched moves. Keep `weights-and-thresholds.md`'s header echoing
all four numbers (`Doc version`, `Detector version`, `Director version`,
`Recommender version`) so a reader can see at a glance which subsystem last
changed without cross-referencing commit history.

**Agent duties — same discipline as the doc-sync obligation above:** when a
commit bumps a subsystem version, update that subsystem's header line in
`weights-and-thresholds.md` and add a one-line note to its ADR entry in
`docs/adr/vj-system.md` stating the new version. This is a documentation-
sync obligation, not a design gate, same as above.

---

## VJ Training

- Every packaged Auto VJ training bucket under `assets/training/sets/<set>/<bucket>/`
  must include a markdown scorecard at `scorecard.md`.
- Scorecards must include at minimum: row counts, start/end time, detector lock
  behavior summary, director event counts, profile mix, and lock/director
  ratings.
- Use `drop-ins/training-kit-01/tools/package_training_set.py` to package
  corpus + session logs; do not manually move these files when the script can
  perform the operation.
- Packaging must move all files currently under `logs/` (not only JSONL) into
  the destination bucket.
- Packaging must auto-generate `scorecard.md` from the moved corpus files;
  agents then append human interpretation notes as needed.
- When trimming accidental tail data, preserve evidence of the trim boundary in
  the scorecard notes and avoid broad ID-based filtering that can remove valid
  earlier rows.
- Keep each run immutable by using timestamped corpus filenames and packaging
  each run into the next available bucket letter.
