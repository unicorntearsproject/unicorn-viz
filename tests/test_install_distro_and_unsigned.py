"""Regression tests for two default-install failures (tools audit 2026-11-25).

A-P2-3: ``uv_detect_distro`` sourced ``/etc/os-release`` into the installer's
own scope, so the distro's ``VERSION`` (``44 (Workstation Edition)``)
replaced the version being installed.  A-P2-4: ``resolve_release`` ended on
``[[ -n "$SUMS_ASC_URL" ]] && ...``, which returned 1 for every unsigned
release and stopped ``install.sh`` under ``set -e``.

Signatures are optional in v1 (docs/planning/installers.md, step 5): an
unsigned release installs on its sha256 alone, while a signature that is
present but does not verify stays fatal.  A good signature must verify even
for a user with no (or a keyboxd-based) ``~/.gnupg``: GnuPG 2.4 ignores
``--keyring`` there, which turned every good signature into a failed
install (found while writing these tests, 2026-12-05).  The install functions run here
from a fake ``file://`` release; nothing is downloaded or installed.  The
environment is scrubbed of ``GIT_*`` and ``HOME`` points into the fixture.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_LIB = _ROOT / 'tools' / 'install' / 'lib.sh'
_INSTALL = _ROOT / 'install.sh'
_SCRATCH = Path('/mnt/scratch/unicorn-viz/tools-fix')
_VERSION = '0.9.1'
_TARBALL = f'unicorn-viz-{_VERSION}.tar.gz'


@pytest.fixture
def base(tmp_path: Path) -> Iterator[Path]:
    """A fresh fixture root: on the scratch disk when present, else tmp_path."""
    if _SCRATCH.parent.is_dir():
        _SCRATCH.mkdir(exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix='install-', dir=_SCRATCH)).resolve()
        assert root.parent == _SCRATCH
        yield root
        shutil.rmtree(root)
    else:
        yield tmp_path


def _env(base: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    (base / 'home').mkdir(exist_ok=True)
    env.update(HOME=str(base / 'home'), UV_JSON_PYTHON=sys.executable)
    env.update(extra)
    return env


def _bash(base: Path, snippet: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(['bash', '-c', snippet], capture_output=True, text=True,
                          timeout=60, check=False, env=_env(base, **env))


# --- A-P2-3: os-release must not clobber the installer's variables ----------

def _detect(base: Path, os_release: str) -> list[str]:
    fake = base / 'os-release'
    fake.write_text(os_release)
    proc = _bash(base, f'source "{_LIB}"; VERSION=1.2.3; NAME=keep; '
                       f'UV_OS_RELEASE_FILE="{fake}" uv_detect_distro; '
                       'echo "$VERSION|$NAME|$UV_DISTRO_ID|$UV_DISTRO_LIKE|$UV_DISTRO_FAMILY"')
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip().split('|')


def test_os_release_does_not_overwrite_version(base: Path) -> None:
    fields = _detect(base, 'NAME="Fedora Linux"\nVERSION="44 (Workstation Edition)"\n'
                           'ID=fedora\nVERSION_ID=44\n')
    assert fields == ['1.2.3', 'keep', 'fedora', '', 'dnf']


def test_os_release_id_like_still_picks_the_family(base: Path) -> None:
    fields = _detect(base, 'NAME="Pop"\nVERSION="24.04 LTS"\nID=elementary\n'
                           'ID_LIKE="ubuntu debian"\n')
    assert fields == ['1.2.3', 'keep', 'elementary', 'ubuntu debian', 'apt']


def test_missing_os_release_is_a_clear_error(base: Path) -> None:
    proc = _bash(base, f'source "{_LIB}"; UV_OS_RELEASE_FILE="{base}/none" uv_detect_distro')
    assert proc.returncode != 0
    assert 'Cannot detect Linux distribution' in proc.stderr


# --- A-P2-4: unsigned releases install on sha256; bad signatures stop -------

def _release(base: Path, signatures: dict[str, str] | None) -> Path:
    rel = base / 'release'
    (rel / _VERSION).mkdir(parents=True)
    tar = rel / _VERSION / _TARBALL
    tar.write_bytes(b'not really a tarball')
    sha = hashlib.sha256(tar.read_bytes()).hexdigest()
    entry: dict[str, object] = {
        'artifacts': {'source': {'url': f'{_VERSION}/{_TARBALL}', 'sha256': sha}}}
    if signatures is not None:
        entry['signatures'] = signatures
    (rel / 'manifest.json').write_text(json.dumps({
        'channels': {'stable': {'version': _VERSION}},
        'releases': {_VERSION: entry}}))
    (rel / _VERSION / 'SHA256SUMS').write_text(f'{sha}  {_TARBALL}\n')
    return rel


def _resolve_and_verify(base: Path, rel: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run install.sh's own resolve_release + verify_release_signature."""
    text = _INSTALL.read_text()
    funcs = []
    for name in ('resolve_release', 'verify_release_signature'):
        start = text.index(f'\n{name}() {{\n') + 1
        funcs.append(text[start:text.index('\n}\n', start) + 3])
    script = base / 'resolve.sh'
    script.write_text(
        'set -Eeuo pipefail\n'
        f'source "{_LIB}"\n'
        f'SCRIPT_DIR="{base}/no-script-dir"; FROM_DIR="{rel}"\n'
        f'MANIFEST_URL="file://{rel}/manifest.json"; CHANNEL=stable; VERSION=""\n'
        'SRC_URL=""; SRC_SHA256=""; SUMS_URL=""; SUMS_ASC_URL=""\n'
        f'TMP_DIR="{base}/tmp"; mkdir -p "$TMP_DIR"\n'
        + ''.join(funcs)
        + 'resolve_release\nverify_release_signature\necho "RESOLVED $VERSION $SRC_SHA256"\n')
    try:
        return subprocess.run(['bash', str(script)], capture_output=True, text=True,
                              timeout=60, check=False, env=_env(base, **env))
    finally:
        # install.sh's own EXIT trap does this; the extracted functions don't.
        for home in (base / 'tmp' / 'gnupg', base / 'home' / '.gnupg'):
            if home.is_dir() and shutil.which('gpgconf'):
                subprocess.run(['gpgconf', '--homedir', str(home), '--kill', 'all'],
                               check=False, capture_output=True, timeout=30,
                               env=_env(base))


def test_unsigned_release_resolves_on_sha256(base: Path) -> None:
    rel = _release(base, signatures=None)
    proc = _resolve_and_verify(base, rel)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    sha = hashlib.sha256((rel / _VERSION / _TARBALL).read_bytes()).hexdigest()
    assert f'RESOLVED {_VERSION} {sha}' in proc.stdout
    assert 'No release signature published' in proc.stdout


def test_sums_without_signature_counts_as_unsigned(base: Path) -> None:
    rel = _release(base, signatures={'sha256sums': f'{_VERSION}/SHA256SUMS'})
    proc = _resolve_and_verify(base, rel)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert 'No release signature published' in proc.stdout


@pytest.fixture
def gnupg(base: Path) -> Iterator[Path]:
    """A throwaway GnuPG home with one passphrase-less signing key."""
    if shutil.which('gpg') is None or shutil.which('gpgconf') is None:
        pytest.skip('gpg not installed')
    home = Path(tempfile.mkdtemp(prefix='gnupg-', dir=base))
    home.chmod(0o700)
    env = _env(base, GNUPGHOME=str(home))
    try:
        subprocess.run(['gpg', '--batch', '--quiet', '--passphrase', '',
                        '--quick-gen-key', 'fixture <fixture@example.invalid>',
                        'ed25519', 'sign', 'never'],
                       check=True, capture_output=True, timeout=60, env=env)
        yield home
    finally:
        subprocess.run(['gpgconf', '--kill', 'all'], check=False,
                       capture_output=True, timeout=30, env=env)


def _sign(base: Path, gnupg: Path, rel: Path) -> Path:
    env = _env(base, GNUPGHOME=str(gnupg))
    sums = rel / _VERSION / 'SHA256SUMS'
    subprocess.run(['gpg', '--batch', '--quiet', '--yes', '--armor', '--detach-sign',
                    '--output', f'{sums}.asc', str(sums)],
                   check=True, capture_output=True, timeout=60, env=env)
    key = base / 'release-key.asc'
    key.write_text(subprocess.run(['gpg', '--batch', '--armor', '--export'], check=True,
                                  capture_output=True, text=True, timeout=60,
                                  env=env).stdout)
    return key


def test_good_signature_verifies(base: Path, gnupg: Path) -> None:
    rel = _release(base, signatures={'sha256sums': f'{_VERSION}/SHA256SUMS',
                                     'sha256sums_asc': f'{_VERSION}/SHA256SUMS.asc'})
    key = _sign(base, gnupg, rel)
    proc = _resolve_and_verify(base, rel, UV_RELEASE_KEY=str(key))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert 'Release signature verified' in proc.stdout
    # The user's own GnuPG home is never created or touched.
    assert not (base / 'home' / '.gnupg').exists()


def test_bad_signature_is_fatal(base: Path, gnupg: Path) -> None:
    rel = _release(base, signatures={'sha256sums': f'{_VERSION}/SHA256SUMS',
                                     'sha256sums_asc': f'{_VERSION}/SHA256SUMS.asc'})
    key = _sign(base, gnupg, rel)
    with (rel / _VERSION / 'SHA256SUMS').open('a') as handle:
        handle.write(f'{"0" * 64}  tampered.tar.gz\n')
    proc = _resolve_and_verify(base, rel, UV_RELEASE_KEY=str(key))
    assert proc.returncode != 0
    assert 'RESOLVED' not in proc.stdout
    assert 'signature verification FAILED' in proc.stderr
