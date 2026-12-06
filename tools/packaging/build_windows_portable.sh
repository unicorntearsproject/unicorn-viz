#!/usr/bin/env bash
#
# build_windows_portable.sh — build UnicornViz-Portable-<version>-win-x64.zip
# on any host (installer plan §18 Block E1).
#
# Layout inside the zip:
#   UnicornViz/unicornviz/, assets/           curated payload (stage_payload.sh)
#   UnicornViz/runtime/python/                python-build-standalone for Windows
#   UnicornViz/runtime/python/Lib/site-packages   pinned deps, cross-installed
#   UnicornViz/unicorn-viz.cmd                launcher (sets UNICORNVIZ_APP_ROOT)
#
# Dependencies are cross-installed with pip's --platform/--python-version/
# --target support (wheels only), so this runs on Linux/macOS/Windows alike.
# The result is BUILT here and must be VERIFIED on Windows (double-click
# unicorn-viz.cmd; `unicorn-viz.cmd --self-test`) — see plan §18 Block E.
#
# Usage:
#   tools/packaging/build_windows_portable.sh [--version X.Y.Z] [--output-dir dir]  # default: $UV_DIST_DIR,
#                                             # else ~/projects/_software-dist if present, else dist/
#                                             [--source-dir dir] [--runtime-flavor ft|gil]  # default ft (3.14 free-threaded)
#                                             [--payload-out dir]   # also leave the assembled
#                                                                   # UnicornViz/ tree here for Inno Setup
#                                             [--dropins pack.txt]  # ship a drop-in pack (see
#                                                                   # stage_payload.sh --dropins)
#                                             [--vlc-installer vlc-*-win64.exe]  # bundle the official
#                                                                   # VLC installer for media-01
#                                             [--vlc-sha256 <hex>]  # required with --vlc-installer: the
#                                                                   # installer's sha256 from videolan.org
#                                             [--label for-DJs]     # zip name: UnicornViz-Portable-<label>-...
#                                             [--demucs-models htdemucs,htdemucs_ft|none]
#                                                                   # stem-separation weights to ship under
#                                                                   # vendor\demucs (default: htdemucs whenever
#                                                                   # the pack installs demucs; cache in
#                                                                   # $UV_DEMUCS_CACHE or <tmp>/uv-demucs-cache)
#
# The finished zip gets a <zip>.sha256 beside it (sha256sum format), written
# once and never replaced, like the zip itself.

set -Eeuo pipefail

# Scratch space for builds: $TMPDIR if set, else /var/tmp where it exists
# (disk-backed on Linux; /tmp is tmpfs and too small for 200 MB staging trees),
# else the platform default (Git Bash on Windows has no /var/tmp).
build_tmp_base() {
  if [[ -n "${TMPDIR:-}" && -d "${TMPDIR}" ]]; then echo "$TMPDIR"
  elif [[ -d /var/tmp ]]; then echo /var/tmp
  else dirname "$(mktemp -u)"
  fi
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

VERSION=""
# Where finished bundles land. $UV_DIST_DIR wins; on the owner's box the
# hand-off folder ~/projects/_software-dist/ is used when it exists (builds
# from 2026-09-09 on are collected there); otherwise the repo's dist/.
dist_default() {
  if [[ -n "${UV_DIST_DIR:-}" ]]; then echo "$UV_DIST_DIR"
  elif [[ -d "${HOME}/projects/_software-dist" ]]; then echo "${HOME}/projects/_software-dist"
  else echo "${REPO_ROOT}/dist"
  fi
}
OUTPUT_DIR="$(dist_default)"
SOURCE_DIR="${REPO_ROOT}"
# Runtime flavor: ft = CPython 3.14 free-threaded (default; fixes W1, the
# SharedMemory(track=) break of 3.11 that stops every mixer track load), needs
# our win_amd64 cp314t wheels from the wheelhouse; gil = the legacy 3.11 bundle.
RUNTIME_FLAVOR="${UV_RUNTIME_FLAVOR:-ft}"
PYVER=""
PAYLOAD_OUT=""
DROPINS_FILE=""
VLC_INSTALLER=""
VLC_SHA256=""
LABEL=""
DEMUCS_MODELS="auto"

log() { echo "[win-portable] $*" >&2; }
die() { echo "[win-portable] ERROR: $*" >&2; exit 1; }
usage() { sed -n '2,/^set -E/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version) VERSION="$2"; shift 2 ;;
    --output-dir) OUTPUT_DIR="$2"; shift 2 ;;
    --source-dir) SOURCE_DIR="$2"; shift 2 ;;
    --python-version) PYVER="$2"; shift 2 ;;
    --runtime-flavor) RUNTIME_FLAVOR="$2"; shift 2 ;;
    --payload-out) PAYLOAD_OUT="$2"; shift 2 ;;
    --dropins) DROPINS_FILE="$2"; shift 2 ;;
    --vlc-installer) VLC_INSTALLER="$2"; shift 2 ;;
    --vlc-sha256) VLC_SHA256="$2"; shift 2 ;;
    --label) LABEL="$2"; shift 2 ;;
    --demucs-models) DEMUCS_MODELS="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown argument: $1" ;;
  esac
done

SOURCE_DIR="$(cd "$SOURCE_DIR" && pwd)"
if [[ -z "$VERSION" ]]; then
  VERSION="$(sed -n "s/^__version__ = ['\"]\([^'\"]*\)['\"].*/\1/p" "${SOURCE_DIR}/unicornviz/__init__.py" | head -n1)"
fi
[[ -n "$VERSION" ]] || die "Could not determine the version (pass --version)"
# The bundled VLC installer is run on the user's machine: it ships only when
# it matches a sha256 the builder vouches for (tools audit 2026-11-25,
# A-P2-10).  Checked up front, before any provisioning.
if [[ -n "$VLC_INSTALLER" ]]; then
  [[ -f "$VLC_INSTALLER" ]] || die "--vlc-installer: no such file: ${VLC_INSTALLER}"
  [[ "$VLC_SHA256" =~ ^[0-9a-fA-F]{64}$ ]] \
    || die "--vlc-installer needs --vlc-sha256 <hex> (the sha256 published on videolan.org)"
  vlc_have="$(sha256sum "$VLC_INSTALLER" | awk '{print $1}')"
  [[ "$vlc_have" == "${VLC_SHA256,,}" ]] \
    || die "--vlc-installer: sha256 ${vlc_have} does not match --vlc-sha256 ${VLC_SHA256}"
fi
case "$RUNTIME_FLAVOR" in
  gil) : "${PYVER:=3.11}"; ABI="cp${PYVER//./}" ;;
  ft)  : "${PYVER:=3.14}"; ABI="cp${PYVER//./}t" ;;
  *) die "Unknown --runtime-flavor '${RUNTIME_FLAVOR}' (expected gil or ft)" ;;
esac

HOST_PY="${REPO_ROOT}/.venv/bin/python"
[[ -x "$HOST_PY" ]] || HOST_PY="$(command -v python3 || true)"
[[ -n "$HOST_PY" ]] || die "python3 is required on the build host"

# Absolute paths: the zip is written from inside the work dir, and CI passes
# relative --output-dir / --payload-out (that is how the first Windows CI run
# died with "No such file: dist/...zip").
mkdir -p "$OUTPUT_DIR"; OUTPUT_DIR="$(cd "$OUTPUT_DIR" && pwd)"
if [[ -n "$PAYLOAD_OUT" ]]; then mkdir -p "$PAYLOAD_OUT"; PAYLOAD_OUT="$(cd "$PAYLOAD_OUT" && pwd)"; fi
# A published build is never replaced (earlier builds are kept): refuse up
# front, before an hour of provisioning, when this version+label already exists.
ZIP="${OUTPUT_DIR}/UnicornViz-Portable${LABEL:+-${LABEL}}-${VERSION}-win-x64.zip"
[[ ! -e "$ZIP" ]] || die "${ZIP} already exists; bump the version or pass a different --label / --output-dir"
[[ ! -e "${ZIP}.sha256" ]] || die "${ZIP}.sha256 already exists; bump the version or pass a different --label / --output-dir"
ZIP_PART="${ZIP}.part"
WORK="$(mktemp -d -p "$(build_tmp_base)")"
trap 'rm -rf "$WORK"; rm -f "$ZIP_PART"' EXIT
APP="${WORK}/UnicornViz"

log "Staging curated payload${DROPINS_FILE:+ + drop-in pack ${DROPINS_FILE}}"
stage_args=(--source-dir "$SOURCE_DIR" --dest "$APP" --wheel-platform windows)
[[ -n "$DROPINS_FILE" ]] && stage_args+=(--dropins "$DROPINS_FILE")
"${SCRIPT_DIR}/stage_payload.sh" "${stage_args[@]}" >/dev/null

log "Provisioning the Windows runtime (python-build-standalone, x86_64)"
"${SCRIPT_DIR}/fetch_runtime.sh" --dest "${APP}/runtime" --os windows --arch x86_64 --flavor "$RUNTIME_FLAVOR" >/dev/null
[[ -f "${APP}/runtime/python/python.exe" ]] || die "python.exe missing after runtime provisioning"

SITE="${APP}/runtime/python/Lib/site-packages"
# A free-threaded build needs our own win_amd64 cp314t wheels (PyPI has none).
# On the owner's box stage_payload.sh found them in the local wheelhouse; anywhere
# else (CI) fetch them from the GitHub release, verified against the sha256 file
# committed in the repo.
if [[ "$RUNTIME_FLAVOR" == "ft" && ! -d "${APP}/wheelhouse" ]]; then
  log "No local wheelhouse: fetching the verified win_amd64 cp314t wheels"
  "${SCRIPT_DIR}/fetch_wheelhouse.sh" --platform windows --dest "${APP}/wheelhouse" >/dev/null
fi
WHEEL_ARGS=()
[[ -d "${APP}/wheelhouse" ]] && WHEEL_ARGS=(--find-links "${APP}/wheelhouse")
CROSS_PIP=("$HOST_PY" -m pip install --quiet --upgrade --no-compile
  --target "$SITE"
  --platform win_amd64 --python-version "$PYVER" --implementation cp --abi "$ABI"
  --only-binary=:all: "${WHEEL_ARGS[@]}")
log "Cross-installing pinned dependencies for win_amd64 / ${ABI} (wheels only)"
# --no-compile: bytecode would be produced by the HOST interpreter (wrong
# version for the Windows runtime); Windows compiles its own on first run.
if [[ "$RUNTIME_FLAVOR" == "gil" ]]; then
  EXTRA_REQS=()
  [[ -f "${APP}/requirements-dropins.txt" ]] && EXTRA_REQS=(-r "${APP}/requirements-dropins.txt")
  "${CROSS_PIP[@]}" -r "${APP}/requirements.txt" "${EXTRA_REQS[@]}" >&2
else
  # Free-threaded: the core set is strict, but drop-in dependencies are
  # optional by design and some have no cp314t wheel (demucs, mediapipe,
  # usd-core), so each requirement installs on its own and a miss is a warning
  # (that drop-in runs without it) instead of a failed build.
  "${CROSS_PIP[@]}" -r "${APP}/requirements.txt" >&2
  if [[ -f "${APP}/requirements-dropins.txt" ]]; then
    while IFS= read -r req; do
      [[ -z "$req" ]] && continue
      if [[ "$req" == mediapipe* ]]; then
        # mediapipe's dependency chain pulls opencv-contrib-python, which owns
        # the same cv2 path as the core's opencv-python-headless: --no-deps.
        { "${CROSS_PIP[@]}" --no-deps "$req" >&2 \
          && "${CROSS_PIP[@]}" -c "${APP}/requirements.txt" absl-py flatbuffers >&2; } \
          || log "WARNING: skipped ${req}: no ${ABI} build; the drop-in that needs it runs without it"
        continue
      fi
      "${CROSS_PIP[@]}" -c "${APP}/requirements.txt" "$req" >&2 \
        || log "WARNING: skipped ${req}: no ${ABI} build; the drop-in that needs it runs without it"
    done < "${APP}/requirements-dropins.txt"
  fi
fi
find "$SITE" -type d -name __pycache__ -prune -exec rm -rf {} +
# The wheels are installed; the staged wheelhouse was only pip's source for them.
rm -rf "${APP}/wheelhouse"

# Stem-separation weights. Without --repo, demucs asks the HuggingFace hub
# first and only then its torch-hub cache, so a seeded cache would not keep a
# bundle offline. The launchers export UNICORNVIZ_DEMUCS_REPO=vendor\demucs and
# dj-mixer passes it as --repo, which reads only that directory. The download
# list and checksums come from the installed demucs package itself.
if [[ "$DEMUCS_MODELS" != "none" && -f "${SITE}/demucs/remote/files.txt" ]]; then
  [[ "$DEMUCS_MODELS" == "auto" ]] && DEMUCS_MODELS="htdemucs"
  DEMUCS_CACHE="${UV_DEMUCS_CACHE:-$(build_tmp_base)/uv-demucs-cache}"
  log "Bundling demucs weights: ${DEMUCS_MODELS} (cache: ${DEMUCS_CACHE})"
  "$HOST_PY" "${SCRIPT_DIR}/demucs_weights.py" "${SITE}/demucs/remote" "$DEMUCS_CACHE" \
    "${APP}/vendor/demucs" "$DEMUCS_MODELS"
fi

log "Writing launchers"
mkdir -p "${APP}/tools" "${APP}/vendor"
# Launcher. Double-click (no arguments): hand off to pythonw.exe with `start`
# and exit, so no console window stays behind the visualizer. With arguments
# (--self-test, --help, --windowed ...) run python.exe in this console so the
# output is visible. The VLC pre-flight is skipped for --self-test (headless CI).
printf '%s\r\n' \
  '@echo off' \
  'setlocal' \
  'rem Unicorn Viz portable launcher: assets resolve under this folder.' \
  'set "UNICORNVIZ_APP_ROOT=%~dp0"' \
  'set "PYTHONPATH=%~dp0;%PYTHONPATH%"' \
  'if exist "%~dp0vendor\demucs\" set "UNICORNVIZ_DEMUCS_REPO=%~dp0vendor\demucs"' \
  'echo %* | findstr /C:"--self-test" >nul || powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\vlc-check.ps1" -Vendor "%~dp0vendor"' \
  'if "%~1"=="" (' \
  '  start "" /D "%~dp0" "%~dp0runtime\python\pythonw.exe" -m unicornviz' \
  '  exit /b 0' \
  ')' \
  '"%~dp0runtime\python\python.exe" -m unicornviz %*' \
  > "${APP}/unicorn-viz.cmd"
# GUI launcher for shortcuts: no console window; same VLC pre-flight.
# shellcheck disable=SC2016  # PowerShell source, deliberately not expanded by bash
printf '%s\r\n' \
  '# Unicorn Viz GUI launcher (used by the Start-menu / desktop shortcuts).' \
  '$root = Split-Path -Parent $PSScriptRoot' \
  '$env:UNICORNVIZ_APP_ROOT = $root' \
  '$env:PYTHONPATH = "$root;$env:PYTHONPATH"' \
  'if (Test-Path "$root\vendor\demucs") { $env:UNICORNVIZ_DEMUCS_REPO = "$root\vendor\demucs" }' \
  '& "$root\tools\vlc-check.ps1" -Vendor "$root\vendor"' \
  'Start-Process -FilePath "$root\runtime\python\pythonw.exe" -ArgumentList @("-m", "unicornviz") -WorkingDirectory $root' \
  > "${APP}/tools/unicorn-viz-gui.ps1"
# VLC pre-flight: media-01 binds libvlc through python-vlc. If VLC is absent,
# offer the bundled official installer (vendor\vlc-*-win64.exe) when present,
# else the download page. Never blocks the app: media-01 just stays off.
# shellcheck disable=SC2016  # PowerShell source, deliberately not expanded by bash
printf '%s\r\n' \
  'param([string]$Vendor = "")' \
  '$candidates = @()' \
  'try { $ip = (Get-ItemProperty "HKLM:\SOFTWARE\VideoLAN\VLC" -ErrorAction Stop).InstallDir; if ($ip) { $candidates += (Join-Path $ip "libvlc.dll") } } catch {}' \
  'if ($env:ProgramFiles) { $candidates += (Join-Path $env:ProgramFiles "VideoLAN\VLC\libvlc.dll") }' \
  'if (${env:ProgramFiles(x86)}) { $candidates += (Join-Path ${env:ProgramFiles(x86)} "VideoLAN\VLC\libvlc.dll") }' \
  'foreach ($c in $candidates) { if (Test-Path $c) { exit 0 } }' \
  'Add-Type -AssemblyName System.Windows.Forms' \
  '$title = "Unicorn Viz - VLC needed for the media player"' \
  '$installer = $null' \
  'if ($Vendor -and (Test-Path $Vendor)) { $installer = Get-ChildItem -Path $Vendor -Filter "vlc-*-win64.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 }' \
  'if ($installer) {' \
  '  $msg = "The built-in media player needs VLC, which is not installed.`n`nInstall VLC now? Unicorn Viz starts afterwards either way; without VLC the media player stays off."' \
  '  $r = [System.Windows.Forms.MessageBox]::Show($msg, $title, "YesNo", "Question")' \
  '  if ($r -eq "Yes") { Start-Process -FilePath $installer.FullName -Wait }' \
  '} else {' \
  '  $msg = "The built-in media player needs VLC, which is not installed.`n`nOpen the VLC download page now? (https://www.videolan.org/vlc/download-windows.html)`nUnicorn Viz starts afterwards either way; without VLC the media player stays off."' \
  '  $r = [System.Windows.Forms.MessageBox]::Show($msg, $title, "YesNo", "Question")' \
  '  if ($r -eq "Yes") { Start-Process "https://www.videolan.org/vlc/download-windows.html" }' \
  '}' \
  'exit 0' \
  > "${APP}/tools/vlc-check.ps1"
if [[ -n "$VLC_INSTALLER" ]]; then
  [[ -f "$VLC_INSTALLER" ]] || die "--vlc-installer: no such file: ${VLC_INSTALLER}"
  cp "$VLC_INSTALLER" "${APP}/vendor/"; log "Bundled VLC installer: $(basename "$VLC_INSTALLER")"
fi
DROPIN_NOTE=""
if [[ -d "${APP}/drop-ins" ]]; then
  DROPIN_NOTE="Included drop-ins: $(find "${APP}/drop-ins" -mindepth 1 -maxdepth 1 -type d -printf '%f ' | sort)"
fi
printf '%s\r\n' \
  "Unicorn Viz ${VERSION}${LABEL:+ (${LABEL})} - portable build for Windows 10/11 (x64)" \
  '' \
  'Run:        double-click unicorn-viz.cmd (or run it from a terminal with options)' \
  '            tools\unicorn-viz-gui.ps1 starts it without a console window (used by the' \
  '            installer shortcuts); a normal user never needs it.' \
  'Check:      unicorn-viz.cmd --self-test   (lists what is installed and which drop-ins are live)' \
  'Uninstall:  delete this folder' \
  '' \
  'Stem separation (dj-mixer) uses the demucs weights bundled under vendor\demucs, so the' \
  'first extraction needs no download.' \
  '' \
  'Media player (media-01) needs VLC. If it is missing, the launcher offers to install it' \
  '(bundled installer under vendor\, or the download page). Everything else runs without it.' \
  '' \
  "$DROPIN_NOTE" \
  '' \
  'This build is unsigned: on first run Windows SmartScreen may show "Windows' \
  'protected your PC" - choose "More info" then "Run anyway".' \
  > "${APP}/README-PORTABLE.txt"

# Leave the assembled tree for Inno Setup (packaging/windows/UnicornViz.iss
# packages it via /DPayloadDir). This block sits right before zipping so the
# tree is complete; an earlier edit deleted it and CI's ISCC step found no tree.
if [[ -n "$PAYLOAD_OUT" ]]; then
  log "Leaving the assembled tree at ${PAYLOAD_OUT}/UnicornViz (for packaging/windows/UnicornViz.iss)"
  rm -rf "${PAYLOAD_OUT}/UnicornViz"
  cp -a "$APP" "${PAYLOAD_OUT}/UnicornViz"
  [[ -f "${PAYLOAD_OUT}/UnicornViz/LICENSE" ]] || die "payload-out tree is missing LICENSE"
fi

# Written beside the target and renamed once it passes the sanity check, so a
# failed zip step never leaves a half-written file under the final name.
log "Zipping → ${ZIP}"
# Entries sit at the zip root (no UnicornViz/ prefix): Windows "Extract All"
# then produces a single folder named after the zip, not <zip>\\UnicornViz\\.
"$HOST_PY" - "$ZIP_PART" "$APP" <<'PYZ'
import os, sys, zipfile
zip_path, app = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
    for root, dirs, files in os.walk(app):
        dirs.sort()
        for name in sorted(files):
            full = os.path.join(root, name)
            zf.write(full, os.path.relpath(full, app))
PYZ

# Sanity: junk-free, runtime present, native wheels really are Windows ones.
"$HOST_PY" - "$ZIP_PART" "$DROPINS_FILE" <<'PY'
import sys, zipfile
names = zipfile.ZipFile(sys.argv[1]).namelist()
top = {n.split('/')[0] for n in names}
forbidden = {'.git', '.venv', '.venv-runtime', 'logs', 'docs', 'tests', 'build', 'recordings', 'screenshots'}
if not sys.argv[2]:
    forbidden.add('drop-ins')  # only a --dropins pack may ship drop-ins
bad = sorted(top & forbidden)
assert not bad, f'junk in zip: {bad[:5]}'
assert 'runtime/python/python.exe' in names, 'python.exe missing'
assert 'unicorn-viz.cmd' in names and 'tools/unicorn-viz-gui.ps1' in names and 'tools/vlc-check.ps1' in names, 'launcher missing'
pyd = [n for n in names if n.endswith('.pyd')]
assert pyd, 'no .pyd extension modules: cross-install did not produce Windows wheels'
assert not any(n.endswith('.so') for n in names if 'site-packages' in n), 'Linux .so files leaked into site-packages'
assert not any('__pycache__' in n for n in names if 'site-packages' in n), 'host bytecode leaked into site-packages'
print(f'ok: {len(names)} entries, {len(pyd)} Windows extension modules', file=sys.stderr)
PY
mv -n "$ZIP_PART" "$ZIP"
[[ ! -e "$ZIP_PART" ]] || die "${ZIP} appeared during the build; not replacing it"
# Record the zip's hash beside it (nothing recorded it before; tools audit
# 2026-11-25, A-P2-10): written to a temp name and renamed, never replaced.
( cd "$OUTPUT_DIR" && sha256sum "$(basename "$ZIP")" > "$(basename "$ZIP").sha256.part" )
mv -n "${ZIP}.sha256.part" "${ZIP}.sha256"
if [[ -e "${ZIP}.sha256.part" ]]; then
  rm -f "${ZIP}.sha256.part"
  die "${ZIP}.sha256 appeared during the build; not replacing it"
fi
log "Built ${ZIP} ($(du -h "$ZIP" | cut -f1)); sha256 in ${ZIP}.sha256"
echo "$ZIP"
