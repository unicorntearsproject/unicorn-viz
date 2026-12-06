#!/usr/bin/env bash
#
# release.sh — build, stage, and (optionally) publish a Unicorn Viz release.
#
# One command produces everything the distribution model in the installer plan
# (§0.1 / §18) needs, into a directory laid out exactly as it will be served:
#
#   <dest>/manifest.json                     merged; older releases stay listed
#   <dest>/<version>/unicorn-viz-<version>.tar.gz   curated source (one-liner)
#   <dest>/<version>/unicorn-viz-*.rpm / *.deb      native packages
#   <dest>/<version>/SHA256SUMS[.asc]
#
# Then, if --s3-url is given, syncs <dest> to S3-compatible storage (Cloudflare
# R2 via --endpoint-url, or plain S3).  Build host and distribution host are
# independent: run this locally and publish anywhere.
#
# Usage:
#   tools/packaging/release.sh [--dest <dir>] [--base-url <url>] [options]
#
# Options:
#   --dest <dir>          Staging directory laid out as served (<dest>/<version>/
#                         + manifest.json). Default: $UV_DIST_DIR/linux, else
#                         ~/projects/_software-dist/linux when that folder
#                         exists (the owner's hand-off folder), else dist/linux
#   --base-url <url>      Public URL <dest> will be served at; written into the
#                         manifest's artifact URLs. Omit for manifest-relative
#                         URLs (hand-off bundles, local staging)
#   --version <X.Y.Z>     Release version (default: unicornviz.__version__); must
#                         equal it unless --allow-dirty
#   --channel <stable|prerelease>
#                         Channel to point at this release (default: prerelease
#                         when the version has a pre-release suffix, else stable)
#   --formats <csv>       Artifacts to build: source,rpm,deb (default: all)
#   --sign <gpg-key-id>   Sign SHA256SUMS with this GPG key (SHA256SUMS.asc)
#   --s3-url <s3://…>     After staging, `aws s3 sync <dest>` to this URL
#   --endpoint-url <url>  S3 endpoint (e.g. https://<acct>.r2.cloudflarestorage.com)
#   --source-dir <path>   Source tree root (default: repository root)
#   --notes-url <url>     Release notes URL recorded in the manifest
#   --dry-run             Print the plan without building or publishing
#   --allow-dirty         Build even if payload members have uncommitted changes
#                         or --version differs from unicornviz.__version__
#   --bundle              Also assemble unicorn-viz-<version>-bundle(.tar.gz): the
#                         artifacts + install.sh + helpers + public key + README,
#                         with a manifest-relative manifest — hand this to users
#                         directly (no hosting needed)
#   -h, --help            Show this help text
#
# Native package versions: rpm/deb forbid '-' in a version, so a pre-release like
# 1.0.0-beta.110 is packaged as 1.0.0~beta.110 ('~' sorts before the final
# release in both dpkg and rpm).  The manifest and tarball keep the real version.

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
CHANNEL=""
DEST=""
BASE_URL=""
FORMATS="source,rpm,deb"
SIGN_KEY=""
S3_URL=""
ENDPOINT_URL=""
SOURCE_DIR="${REPO_ROOT}"
NOTES_URL=""
DRY_RUN=0
ALLOW_DIRTY=0
BUNDLE=0

log() { echo "[release] $*" >&2; }
die() { echo "[release] ERROR: $*" >&2; exit 1; }
usage() { sed -n '2,/^set -E/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dest) DEST="$2"; shift 2 ;;
    --base-url) BASE_URL="$2"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    --channel) CHANNEL="$2"; shift 2 ;;
    --formats) FORMATS="$2"; shift 2 ;;
    --sign) SIGN_KEY="$2"; shift 2 ;;
    --s3-url) S3_URL="$2"; shift 2 ;;
    --endpoint-url) ENDPOINT_URL="$2"; shift 2 ;;
    --source-dir) SOURCE_DIR="$2"; shift 2 ;;
    --notes-url) NOTES_URL="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --allow-dirty) ALLOW_DIRTY=1; shift ;;
    --bundle) BUNDLE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown argument: $1" ;;
  esac
done

# Default landing folder: a "linux" subtree of the hand-off folder, since this
# output is a served tree (version subfolder + manifest), not loose files.
if [[ -z "$DEST" ]]; then
  if [[ -n "${UV_DIST_DIR:-}" ]]; then DEST="${UV_DIST_DIR}/linux"
  elif [[ -d "${HOME}/projects/_software-dist" ]]; then DEST="${HOME}/projects/_software-dist/linux"
  else DEST="${REPO_ROOT}/dist/linux"
  fi
  log "No --dest given; staging into ${DEST}"
fi
SOURCE_DIR="$(cd "$SOURCE_DIR" && pwd)"
BASE_URL="${BASE_URL%/}"

if [[ -z "$VERSION" ]]; then
  VERSION="$(sed -n "s/^__version__ = ['\"]\([^'\"]*\)['\"].*/\1/p" "${SOURCE_DIR}/unicornviz/__init__.py" | head -n1)"
fi
[[ -n "$VERSION" ]] || die "Could not determine the version (pass --version)"
VERSION="${VERSION#v}"
# A release ships the tree's own version: a --version that disagrees with
# unicornviz.__version__ would label one build as another (tools audit
# 2026-11-25, A-P2-9).  --allow-dirty (a build that is not a release of a
# commit anyway) downgrades this to a warning.
TREE_VERSION="$(sed -n "s/^__version__ = ['\"]\([^'\"]*\)['\"].*/\1/p" "${SOURCE_DIR}/unicornviz/__init__.py" 2>/dev/null | head -n1)"
if [[ -n "$TREE_VERSION" && "$VERSION" != "${TREE_VERSION#v}" ]]; then
  if [[ "$ALLOW_DIRTY" -eq 1 ]]; then
    log "WARNING: --version ${VERSION} is not the tree's __version__ ${TREE_VERSION} (--allow-dirty)"
  else
    die "--version ${VERSION} is not the tree's __version__ ${TREE_VERSION}; bump unicornviz/__init__.py instead (or pass --allow-dirty for a throwaway build)"
  fi
fi

if [[ -z "$CHANNEL" ]]; then
  if [[ "$VERSION" == *-* ]]; then CHANNEL="prerelease"; else CHANNEL="stable"; fi
fi
[[ "$CHANNEL" == "stable" || "$CHANNEL" == "prerelease" ]] || die "--channel must be stable or prerelease"

COMMIT="$(git -C "$SOURCE_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown)"
TAG="v${VERSION}"

# A release must correspond to a commit: refuse a tree whose payload members
# carry uncommitted edits (another seat's in-flight work, a mid-run version
# bump) unless the caller opts in. Unrelated dirty files (config.toml, logs)
# do not block. drop-ins covers submodules whose working tree or checked-out
# commit differs from the pinned one (tools audit 2026-11-25, A-P2-9).
IS_GIT=0
git -C "$SOURCE_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 && IS_GIT=1
check_clean_tree() {
  [[ "$IS_GIT" -eq 1 ]] || return 0
  local dirty
  dirty="$(git -C "$SOURCE_DIR" status --porcelain --untracked-files=no -- \
    unicornviz assets requirements.txt pyproject.toml README.md LICENSE \
    THIRD_PARTY_LICENSES.md config.full.example.toml config.dist.toml images \
    drop-ins 2>/dev/null || true)"
  [[ -n "$dirty" ]] || return 0
  if [[ "$ALLOW_DIRTY" -eq 1 ]]; then
    log "WARNING: building from a dirty tree (--allow-dirty):"
    while IFS= read -r line; do log "  $line"; done <<<"$dirty"
  else
    while IFS= read -r line; do log "  $line"; done <<<"$dirty"
    die "payload members have uncommitted changes; commit them (a release is a commit) or pass --allow-dirty"
  fi
}
check_clean_tree
# Staging and packaging run minutes apart (source, rpm, deb each stage on their
# own); a commit landing in between would mix two commits in one release.
START_HEAD=""
[[ "$IS_GIT" -eq 0 ]] || START_HEAD="$(git -C "$SOURCE_DIR" rev-parse HEAD 2>/dev/null || true)"
assert_tree_unchanged() {
  [[ -n "$START_HEAD" ]] || return 0
  local now
  now="$(git -C "$SOURCE_DIR" rev-parse HEAD 2>/dev/null || true)"
  [[ "$now" == "$START_HEAD" ]] \
    || die "HEAD moved during the build (${START_HEAD:0:12} -> ${now:0:12}); nothing from this run was published, rerun from a quiet tree"
  [[ "$ALLOW_DIRTY" -eq 1 ]] || check_clean_tree
}
PKG_VERSION="${VERSION//-/\~}"
OUT="${DEST}/${VERSION}"

PY="${REPO_ROOT}/.venv/bin/python"
[[ -x "$PY" ]] || PY="$(command -v python3 || true)"
[[ -n "$PY" ]] || die "python3 is required on the build host to write manifest.json"

IFS=',' read -ra FMTS <<<"$FORMATS"
for f in "${FMTS[@]}"; do
  case "$f" in
    source|rpm|deb) ;;
    *) die "Unknown format in --formats: ${f}" ;;
  esac
done

log "Release ${VERSION} (${TAG} @ ${COMMIT}) → channel ${CHANNEL}"
log "Formats: ${FORMATS}; staging to ${OUT}; URLs: ${BASE_URL:-manifest-relative}"
[[ -n "$SIGN_KEY" ]] && log "Signing rpm(s) and SHA256SUMS with GPG key ${SIGN_KEY}"
[[ -n "$S3_URL" ]] && log "Will publish to ${S3_URL}${ENDPOINT_URL:+ (endpoint ${ENDPOINT_URL})}"

if [[ "$DRY_RUN" -eq 1 ]]; then
  log "dry-run: nothing built, nothing published."
  exit 0
fi

for f in "${FMTS[@]}"; do
  if [[ "$f" != "source" ]]; then command -v fpm >/dev/null 2>&1 || die "fpm is required for --formats ${f}"; fi
done
[[ -z "$SIGN_KEY" ]] || command -v gpg >/dev/null 2>&1 || die "gpg is required for --sign"
[[ -z "$SIGN_KEY" ]] || command -v rpmsign >/dev/null 2>&1 || log "WARNING: rpmsign not found; rpm packages will not be signed (dnf install rpm-sign)"
[[ -z "$S3_URL" ]] || command -v aws >/dev/null 2>&1 || die "aws CLI is required for --s3-url"

# A published artifact is never replaced or deleted (earlier builds are kept,
# and the Flatpak/Snap manifests pin the tarball's sha256). Refuse before
# building anything; a rebuild needs a version bump.
[[ ! -e "${OUT}/unicorn-viz-${VERSION}.tar.gz" ]] || [[ ! " ${FMTS[*]} " == *" source "* ]] \
  || die "${OUT}/unicorn-viz-${VERSION}.tar.gz already exists; bump the version (published builds are never overwritten)"
if [[ "$BUNDLE" -eq 1 ]]; then
  for existing in "${DEST}/unicorn-viz-${VERSION}-bundle" "${DEST}/unicorn-viz-${VERSION}-bundle.tar.gz"; do
    [[ ! -e "$existing" ]] || die "${existing} already exists; bump the version (published builds are never overwritten)"
  done
fi

WORK="$(mktemp -d -p "$(build_tmp_base)")"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"

NEW_RPMS=()  # only this run's rpms are signed: signing rewrites the file
BUILT=()     # this run's artifacts, published together once the tree is re-checked
# Move one freshly built file into the version dir, refusing to replace.
publish_new() {
  local src="$1" dest
  dest="${OUT}/$(basename "$1")"
  [[ ! -e "$dest" ]] || die "${dest} already exists; bump the version (published builds are never overwritten)"
  mv -n "$src" "$dest"
}

for f in "${FMTS[@]}"; do
  case "$f" in
    source)
      name="unicorn-viz-${VERSION}.tar.gz"
      log "Building ${name} from the curated payload"
      "${SCRIPT_DIR}/stage_payload.sh" --source-dir "$SOURCE_DIR" --dest "${WORK}/unicorn-viz-${VERSION}" >/dev/null
      tar -C "$WORK" -czf "${WORK}/${name}" "unicorn-viz-${VERSION}"
      BUILT+=("${WORK}/${name}")
      ;;
    rpm|deb)
      log "Building ${f} (package version ${PKG_VERSION})"
      "${SCRIPT_DIR}/build_native.sh" --format "$f" --version "$PKG_VERSION" \
        --source-dir "$SOURCE_DIR" --output-dir "${WORK}/native-${f}" >&2
      file="$(find "${WORK}/native-${f}" -maxdepth 1 -type f -name "*.${f}" -printf '%T@ %p\n' | sort -nr | head -n1 | cut -d' ' -f2-)"
      [[ -f "$file" ]] || die "build_native.sh produced no .${f}"
      BUILT+=("$file")
      [[ "$f" != "rpm" ]] || NEW_RPMS+=("${OUT}/$(basename "$file")")
      ;;
  esac
done
# Every artifact is built before any is published, so a tree that changed
# under the build leaves the version dir untouched.
assert_tree_unchanged
for file in "${BUILT[@]}"; do publish_new "$file"; done

# Signing order matters: an rpm signature changes the file, so rpms are signed
# before SHA256SUMS is computed, and SHA256SUMS is signed last. (deb packages
# are covered by the signed SHA256SUMS; per-package deb signing needs
# dpkg-sig, which Fedora does not ship.)
if [[ -n "$SIGN_KEY" ]] && command -v rpmsign >/dev/null 2>&1; then
  # After signing, confirm the embedded signature header names our key (no rpm
  # database needed). A full cryptographic --checksig is only possible when the
  # public key is in the system rpm db (`sudo rpm --import release-key.asc`);
  # rpm refuses private --dbpath databases for unprivileged users under SELinux.
  keyid="$(gpg --batch --with-colons --list-keys "$SIGN_KEY" | awk -F: '/^fpr/{print tolower(substr($10, length($10)-15)); exit}')"
  for rpmfile in "${NEW_RPMS[@]}"; do
    [[ -f "$rpmfile" ]] || continue
    log "Signing $(basename "$rpmfile")"
    rpmsign --define "_gpg_name ${SIGN_KEY}" --addsign "$rpmfile" >&2
    # The signature lives under different header tags depending on the rpm
    # version and key type (OPENPGP / DSAHEADER for ed25519, RSAHEADER / SIGPGP
    # for RSA); take the first tag that carries one.
    sig=""
    for tag in OPENPGP DSAHEADER RSAHEADER SIGPGP; do
      sig="$(rpm -qp --qf "%{${tag}:pgpsig}" "$rpmfile" 2>/dev/null || true)"
      [[ -n "$sig" && "$sig" != "(none)" ]] && break
      sig=""
    done
    [[ "${sig,,}" == *"${keyid:8}"* ]] || die "$(basename "$rpmfile"): signature header does not carry key ${keyid} (got: ${sig:-none})"
    # rpm 4 names imported keys gpg-pubkey-<keyid8>, rpm 6 uses the full
    # fingerprint; match on the key id suffix either way.
    if rpm -q gpg-pubkey --qf '%{NAME}-%{VERSION}\n' 2>/dev/null | grep -qi "${keyid:8}"; then
      rpm --checksig "$rpmfile" >&2
    else
      log "  signed (key ${keyid}); full --checksig skipped: key not in this host's rpm db"
    fi
  done
fi

# SHA256SUMS covers every artifact present in the version dir, not just this
# run's, so incremental runs (source now, rpm/deb later) stay consistent with
# the merged manifest.
log "Writing SHA256SUMS"
( cd "$OUT" && find . -maxdepth 1 -type f \( -name '*.tar.gz' -o -name '*.rpm' -o -name '*.deb' -o -name '*.zip' \) -printf '%f\n' | sort | xargs sha256sum > SHA256SUMS.new )
SUMS_CHANGED=1
if [[ -f "${OUT}/SHA256SUMS" ]] && cmp -s "${OUT}/SHA256SUMS" "${OUT}/SHA256SUMS.new"; then SUMS_CHANGED=0; fi
mv "${OUT}/SHA256SUMS.new" "${OUT}/SHA256SUMS"
SUMS_ASC_ARGS=()
if [[ -n "$SIGN_KEY" ]]; then
  log "Signing SHA256SUMS"
  gpg --batch --yes --armor --detach-sign --local-user "$SIGN_KEY" \
    --output "${OUT}/SHA256SUMS.asc" "${OUT}/SHA256SUMS"
  SUMS_ASC_ARGS=(--sumsfile-asc "${OUT}/SHA256SUMS.asc")
elif [[ -f "${OUT}/SHA256SUMS.asc" && "$SUMS_CHANGED" -eq 0 ]]; then
  SUMS_ASC_ARGS=(--sumsfile-asc "${OUT}/SHA256SUMS.asc")
elif [[ -f "${OUT}/SHA256SUMS.asc" ]]; then
  log "WARNING: SHA256SUMS changed but --sign was not given; removing the stale SHA256SUMS.asc"
  rm -f "${OUT}/SHA256SUMS.asc"
fi

# The manifest lists every artifact in the version dir (keyed by kind), so it
# composes across runs and the bundle manifest below is complete.
artifact_key() {
  case "$1" in
    *.tar.gz) echo "source" ;;
    *.rpm) local a="${1%.rpm}"; echo "rpm-${a##*.}" ;;
    *.deb) local a="${1%.deb}"; echo "deb-${a##*_}" ;;
    *win-x64.zip) echo "win-portable-x64" ;;
    *.zip) echo "zip-$(basename "$1" .zip)" ;;
  esac
}
ARTIFACT_ARGS=()
while IFS= read -r f; do
  ARTIFACT_ARGS+=(--artifact "$(artifact_key "$f")=${OUT}/${f}")
done < <(cd "$OUT" && find . -maxdepth 1 -type f \( -name '*.tar.gz' -o -name '*.rpm' -o -name '*.deb' -o -name '*.zip' \) -printf '%f\n' | sort)

log "Updating ${DEST}/manifest.json"
NOTES_ARGS=()
[[ -n "$NOTES_URL" ]] && NOTES_ARGS=(--notes-url "$NOTES_URL")
"$PY" "${SCRIPT_DIR}/manifest.py" update \
  --manifest "${DEST}/manifest.json" \
  --version "$VERSION" --channel "$CHANNEL" --tag "$TAG" --commit "$COMMIT" \
  --base-url "$BASE_URL" \
  "${ARTIFACT_ARGS[@]}" \
  --sumsfile "${OUT}/SHA256SUMS" "${SUMS_ASC_ARGS[@]}" "${NOTES_ARGS[@]}" >/dev/null

if [[ "$BUNDLE" -eq 1 ]]; then
  BDIR="${DEST}/unicorn-viz-${VERSION}-bundle"
  log "Assembling hand-off bundle ${BDIR}"
  mkdir -p "$BDIR/tools/install" "$BDIR/tools/packaging"
  cp -a "$OUT" "${BDIR}/${VERSION}"
  cp "${REPO_ROOT}/install.sh" "$BDIR/"; chmod +x "$BDIR/install.sh"
  cp "${REPO_ROOT}/tools/install/lib.sh" "${REPO_ROOT}/tools/install/uninstall_linux.sh" "$BDIR/tools/install/"
  cp "${REPO_ROOT}/tools/packaging/fetch_runtime.sh" "$BDIR/tools/packaging/"
  [[ -f "${REPO_ROOT}/docs/release-key.asc" ]] && cp "${REPO_ROOT}/docs/release-key.asc" "$BDIR/release-key.asc"
  # bundle manifest: same artifacts, manifest-relative URLs so it works from any path
  "$PY" "${SCRIPT_DIR}/manifest.py" update --manifest "${BDIR}/manifest.json" \
    --version "$VERSION" --channel "$CHANNEL" --tag "$TAG" --commit "$COMMIT" --base-url "" \
    "${ARTIFACT_ARGS[@]}" --sumsfile "${OUT}/SHA256SUMS" "${SUMS_ASC_ARGS[@]}" "${NOTES_ARGS[@]}" >/dev/null
  cat > "${BDIR}/README-BUNDLE.txt" <<EOF
Unicorn Viz ${VERSION} — hand-off bundle (${TAG} @ ${COMMIT})

Everything in this folder is also listed in manifest.json with sha256 sums.

LINUX, any distro (recommended): the self-contained installer
    ./install.sh --from .
  It installs system libraries (asks for sudo once), a bundled Python runtime,
  the app, and a menu entry. Options: ./install.sh --help
  Uninstall: ./install.sh --uninstall

FEDORA / RHEL:       sudo dnf install ./${VERSION}/unicorn-viz-*.rpm
UBUNTU / DEBIAN:     sudo apt install ./${VERSION}/unicorn-viz_*.deb
WINDOWS (preview):   unzip ${VERSION}/UnicornViz-Portable-*-win-x64.zip, run unicorn-viz.cmd
                     (unsigned: SmartScreen -> "More info" -> "Run anyway")

VERIFY (optional):
    cd ${VERSION} && sha256sum -c SHA256SUMS
    gpg --import ../release-key.asc && gpg --verify SHA256SUMS.asc SHA256SUMS
    sudo rpm --import ../release-key.asc && rpm --checksig unicorn-viz-*.rpm   # rpm only

After installing, run:  unicorn-viz --self-test   (checks the install, no window)
EOF
  ( cd "$DEST" && tar -czf "unicorn-viz-${VERSION}-bundle.tar.gz" "unicorn-viz-${VERSION}-bundle" )
  log "Bundle: ${DEST}/unicorn-viz-${VERSION}-bundle.tar.gz ($(du -h "${DEST}/unicorn-viz-${VERSION}-bundle.tar.gz" | cut -f1))"
fi

if [[ -n "$S3_URL" ]]; then
  log "Publishing ${DEST} → ${S3_URL}"
  ENDPOINT_ARGS=()
  [[ -n "$ENDPOINT_URL" ]] && ENDPOINT_ARGS=(--endpoint-url "$ENDPOINT_URL")
  aws s3 sync "$DEST" "$S3_URL" "${ENDPOINT_ARGS[@]}" >&2
fi

log "Done."
"$PY" "${SCRIPT_DIR}/manifest.py" show --manifest "${DEST}/manifest.json" >&2
echo "$DEST"
