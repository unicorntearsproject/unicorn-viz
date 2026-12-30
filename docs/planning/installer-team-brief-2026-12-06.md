# Installer Team Brief: Python 3.11 Fallbacks and Open Install Findings

**Owner:** Installer team
**Status:** Open: decisions and work for the installer team; nothing here is started
**Last updated:** 2026-12-30
**Written by:** core-audit seat, at the owner's request
**Source:** [tools audit 2026-11-25](../audits/2026-11-25-tools-audit.md), rechecked against the code on 2026-12-06 (core 1.0.0-beta.209)

This is a hand-off, not a plan. The core-audit seat closed the tools findings
that were fixable without touching installer policy or CI. What is left needs
the installer team, a Windows host or network access.

## 1. The 3.11 fallbacks (the reason for this brief)

What ships is CPython 3.14.7 free-threaded (`ft`). The owner's question on
2026-12-06 was why 3.11 still appears at all after the threading work. It
appears in three fallbacks:

| Where | What happens | Audit id |
| --- | --- | --- |
| `tools/packaging/fetch_runtime.sh:55` | `FLAVOR` defaults to `gil` (3.11.10) when no `--flavor` is passed. `install.sh` bootstraps with that flavor first. Only the 3.14.7 archives have a digest pinned in the repo; the 3.11 archive is checked against a sum from the same release it is downloaded from. | A-P2-6 |
| `tools/install/lib.sh`, `uv_runtime_flavor` | Picks `ft` only on x86-64 with a wheelhouse on hand, and `gil` otherwise, with no warning. Its own comment says 3.11 cannot load a single mixer track. | A-P2-7 |
| `tools/install_windows.ps1` | Uses the system Python 3.11+ and installs 3.11 through winget when none is found. (The portable build and Inno installer use 3.14.7t by default.) Flatpak 25.08 gives 3.13 with the GIL; the Snap recipe, never built, gives 3.12. | A-P2-7 |
| `pyproject.toml:12` | `requires-python = ">=3.11"`, and `install.sh --system-python` takes whatever `python3` is with no check. | A-P2-7 |

The table of affected install and build paths is in the audit under A-P2-7.
The one crash it cited on older Pythons (`SharedMemory(track=False)`) is fixed
in core; the policy question is not.

**Recommendation from the core-audit seat (not decided):**

1. Make `ft` the default in `fetch_runtime.sh`.
2. In `uv_runtime_flavor`, stop falling back silently: when the cp314t wheels
   are missing, fail and say so. Keep 3.11 only behind an explicit
   `UV_RUNTIME_FLAVOR=gil`, or remove the flavor.
3. Raise `requires-python`. The audit says 3.13 (the lowest core can run);
   3.14 matches what ships. Either way the "Python 3.11+" line in the project
   rules changes with it.

**Why this was not just done:** step 2 makes any job that installs from a
plain checkout without a wheelhouse fail where it installs 3.11 today. CI
workflows are the installer team's, so the change and the workflow update
belong together. After editing `lib.sh` or `fetch_runtime.sh`, run
`python tools/update_install_checksums.py` (a core test fails otherwise).

## 2. Other open install findings

| Audit id | What is open | What it needs |
| --- | --- | --- |
| A-P2-5 | Installer integrity still rests on the download host: no embedded release-key fingerprint, the key may come from beside the manifest, and a missing gpg, key or signature only warns. (A missing sha256 is now fatal, and signed sums must list the tarball.) | The owner's release-key fingerprint, and a key policy |
| A-P2-11 | `build_windows_portable.sh` turns every drop-in dependency miss into a warning; there is no allowlist of dependencies that may be absent. | A Windows or cross build with network to verify |
| A-P2-12 | `openai` and `anthropic` are in `requirements.txt` and every bundle but excluded from the license notice; `gen_third_party_licenses.py` passes unknown licenses; rows are missing for `send2trash` and `mediapipe`. | Owner decision: move them to an extra, regenerate `THIRD_PARTY_LICENSES.md` |
| A-P2-16 | `install_windows.ps1` prints "Install complete." after failed pip steps; `--cli` mode in `install_windows.bat` is broken. | A Windows host |
| A-P2-17 | The GUI launcher's Update button uses `--remote`, moving every drop-in off its pin; it can hang. | A Windows host |
| A-P2-18 | Buttons that start PowerShell break when the path contains a space (`UnicornVizGUI.ps1`, `install_windows_gui.ps1`). | A Windows host |
| A-P2-20 | Shipped wheels are built with unpinned tools and `:latest` base images (`build_ft_wheels.sh`, both Containerfiles). | Network to resolve digests; owner approval |

## 3. What changed under you on 2026-12-05 and 12-06

These landed from the audit work and change how the release tooling behaves:

- `stage_payload.sh` checks every staged wheel against the committed
  `wheelhouse-cp314t.sha256` as well as the folder's own `SHA256SUMS`
  (`--trust`). A wheel that is not in the committed list fails the stage.
- `release.sh` refuses a dirty or unpinned `config.dist.toml`, `images/` or
  drop-in, refuses a `--version` that differs from the tree, and publishes
  nothing if HEAD or the payload changes during the build.
- `install.sh` and `lib.sh` embed the sha256 of the helper they download.
- On a read-only install prefix, logs, `runtime/` state, recordings and
  screenshots go to a per-user folder (see `[logging] directory` in
  [configuration.md](../configuration.md)). Drop-ins that keep their own
  `runtime/` files are being moved to the same rule.
- `config.toml` is deprecated (owner, 2026-12-06): do not build installer
  behavior around where it lives.
- Both GLSL hooks run `--strict`, and the docs check fails on a document no
  index page links.

## 4. The GitHub account was renamed (added 2026-12-30)

The account `iDoMeteor` is now `unicorntearsproject` (same account), and the old
name no longer exists. Old addresses work only through GitHub's redirect, which
ends if anyone registers the old name; they could then serve their own files
there. Submodule URLs and the user-facing docs were switched on 2026-12-30.
These packaging files still use the old name and are yours to change:

| Where | Exposure |
| --- | --- |
| `tools/packaging/fetch_wheelhouse.sh:27`, `:36` | `REPO` defaults to `iDoMeteor/unicorn-viz` when `GITHUB_REPOSITORY` is unset, so wheels are **downloaded** through the old name. `stage_payload.sh --trust` would reject a swapped wheel, but only at staging. Change this one first. |
| `tools/packaging/ft-patched/build_windows_patched_wheels.py:141-167` | Fetches the `rtmidi`, `python-rtmidi`, `glcontext` and `moderngl` forks. Pinned by commit, so it would fail rather than build other code. |
| Comments in `build_ft_wheels.sh`, `fetch_patched_sources.py`; `ft-patched/README.md`; `free-threaded-wheels-2026-09-30.md` | Text only |

Tests pin the old name and change with it: `tests/test_ft_patched_fetch.py:119`
and `tests/test_ft_patched_windows_script.py:172`, `:211`. Leave
`ft-patched/as-built/` alone: it records what was actually built. Check whether
any workflow, secret or token refers to the old name as well; the core-audit
seat did not look in `.github/`.

The installer plan itself is [installers.md](installers.md).
