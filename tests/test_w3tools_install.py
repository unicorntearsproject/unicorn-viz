"""Regression tests for tools audit 2026-11-25 installer and release P2s.

- A-P2-5: a manifest without a sha256 for the tarball only warned, and a
  signed ``SHA256SUMS`` that did not list the tarball was accepted.
- A-P2-9: ``release.sh --version`` accepted any version, not the tree's.
- A-P2-14: Arch installs ran ``pacman -Sy`` without ``-u``.
- A-P2-15: ``--uninstall`` ran ``rm -rf`` on any prefix, ``$HOME`` included.
- A-P2-19: ``fetch_wheelhouse.sh`` truncated ``SHA256SUMS`` in its ``--dest``.
- A-P2-21: the wheelhouse ``--find-links`` was word-split, so a path with a
  space broke.

Everything runs from file:// fixtures on the scratch disk with ``GIT_*``
scrubbed and a fake ``HOME``; nothing is downloaded, built or installed,
and nothing runs with sudo (``uv_sudo`` / ``uv_run`` are stubbed to print).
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
_PACKAGING = _ROOT / 'tools' / 'packaging'
_SCRATCH = Path('/mnt/scratch/unicorn-viz/w3-tools')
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


# --- A-P2-5 -----------------------------------------------------------------

def _release(base: Path, sha: bool = True, sums_lists_tarball: bool = True) -> Path:
    rel = base / 'release'
    (rel / _VERSION).mkdir(parents=True)
    tar = rel / _VERSION / _TARBALL
    tar.write_bytes(b'not really a tarball')
    digest = hashlib.sha256(tar.read_bytes()).hexdigest()
    source: dict[str, str] = {'url': f'{_VERSION}/{_TARBALL}'}
    if sha:
        source['sha256'] = digest
    (rel / 'manifest.json').write_text(json.dumps({
        'channels': {'stable': {'version': _VERSION}},
        'releases': {_VERSION: {
            'artifacts': {'source': source},
            'signatures': {'sha256sums': f'{_VERSION}/SHA256SUMS',
                           'sha256sums_asc': f'{_VERSION}/SHA256SUMS.asc'}}}}))
    listed = _TARBALL if sums_lists_tarball else 'unicorn-viz-other.tar.gz'
    (rel / _VERSION / 'SHA256SUMS').write_text(f'{digest}  {listed}\n')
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
        f'TMP_DIR="{base}/work"; mkdir -p "$TMP_DIR"\n'
        + ''.join(funcs)
        + 'resolve_release\nverify_release_signature\necho "RESOLVED $VERSION"\n')
    try:
        return subprocess.run(['bash', str(script)], capture_output=True, text=True,
                              timeout=60, check=False, env=_env(base, **env))
    finally:
        for home in (base / 'work' / 'gnupg', base / 'home' / '.gnupg'):
            if home.is_dir() and shutil.which('gpgconf'):
                subprocess.run(['gpgconf', '--homedir', str(home), '--kill', 'all'],
                               check=False, capture_output=True, timeout=30,
                               env=_env(base))


def test_manifest_without_sha256_is_fatal(base: Path) -> None:
    proc = _resolve_and_verify(base, _release(base, sha=False))
    assert proc.returncode != 0
    assert 'no valid sha256' in proc.stderr
    assert 'RESOLVED' not in proc.stdout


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


def test_signed_sums_that_omit_the_tarball_are_fatal(base: Path, gnupg: Path) -> None:
    rel = _release(base, sums_lists_tarball=False)
    key = _sign(base, gnupg, rel)
    proc = _resolve_and_verify(base, rel, UV_RELEASE_KEY=str(key))
    assert proc.returncode != 0
    assert 'Release signature verified' in proc.stdout   # the signature itself is fine
    assert 'does not list' in proc.stderr
    assert 'RESOLVED' not in proc.stdout


def test_signed_sums_that_list_the_tarball_pass(base: Path, gnupg: Path) -> None:
    rel = _release(base)
    key = _sign(base, gnupg, rel)
    proc = _resolve_and_verify(base, rel, UV_RELEASE_KEY=str(key))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f'RESOLVED {_VERSION}' in proc.stdout


# --- A-P2-14 ----------------------------------------------------------------

def test_arch_deps_do_not_sync_without_upgrading(base: Path) -> None:
    proc = _bash(base, f'source "{_LIB}"; uv_sudo() {{ echo "SUDO $*"; }}; '
                       'uv_detect_distro() { UV_DISTRO_FAMILY=pacman; }; '
                       'uv_install_system_deps python3')
    assert proc.returncode == 0, proc.stderr
    line = next(ln for ln in proc.stdout.splitlines() if 'pacman' in ln)
    words = line.split()
    assert '-Sy' not in words and '-S' in words and '--needed' in words


# --- A-P2-15 ----------------------------------------------------------------

def _uninstall(base: Path, prefix: Path) -> subprocess.CompletedProcess[str]:
    return _bash(base, f'source "{_LIB}"; UV_DRY_RUN=0; '
                       f'uv_uninstall_installation "{prefix}"')


def test_uninstall_refuses_the_home_folder(base: Path) -> None:
    home = base / 'home'
    home.mkdir(exist_ok=True)
    (home / 'precious.txt').write_text('keep me')
    proc = _uninstall(base, home)
    assert proc.returncode != 0
    assert 'Refusing to remove' in proc.stderr
    assert (home / 'precious.txt').read_text() == 'keep me'


def test_uninstall_refuses_a_folder_that_is_not_an_install(base: Path) -> None:
    other = base / 'home' / 'Documents'
    other.mkdir(parents=True)
    (other / 'thesis.odt').write_text('keep me')
    proc = _uninstall(base, other)
    assert proc.returncode != 0
    assert (other / 'thesis.odt').exists()


def test_uninstall_removes_a_real_install(base: Path) -> None:
    prefix = base / 'home' / '.local' / 'share' / 'unicorn-viz'
    (prefix / 'venv' / 'bin').mkdir(parents=True)
    entry = prefix / 'venv' / 'bin' / 'unicorn-viz'
    entry.write_text('#!/bin/sh\n')
    entry.chmod(0o755)
    (prefix / 'assets').mkdir()
    proc = _uninstall(base, prefix)
    assert proc.returncode == 0, proc.stderr
    assert not prefix.exists()


def test_uninstall_of_a_missing_prefix_is_not_an_error(base: Path) -> None:
    proc = _bash(base, f'source "{_LIB}"; UV_DRY_RUN=1; '
                       f'uv_uninstall_installation "{base}/nothing-here"')
    assert proc.returncode == 0, proc.stderr


# --- A-P2-21 ----------------------------------------------------------------

def test_wheelhouse_path_with_a_space_stays_one_argument(base: Path) -> None:
    src = base / 'src dir'
    (src / 'wheelhouse').mkdir(parents=True)
    proc = _bash(base, f'source "{_LIB}"; UV_DRY_RUN=0; UV_NO_DROPIN_DEPS=1; '
                       'uv_run() { printf "<%s>" "$@"; echo; }; '
                       f'uv_create_venv_and_install true "{base}/venv" "{src}"')
    assert proc.returncode == 0, proc.stderr
    installs = [ln for ln in proc.stdout.splitlines() if '<install>' in ln and '<-r>' in ln]
    assert installs
    assert f'<--find-links><{src}/wheelhouse>' in installs[0]


# --- A-P2-19 ----------------------------------------------------------------

def test_fetch_wheelhouse_refuses_an_existing_wheelhouse(base: Path) -> None:
    dest = base / 'wheelhouse'
    dest.mkdir()
    sums = dest / 'SHA256SUMS'
    sums.write_text(f'{"a" * 64}  old-1.0-cp314-cp314t-manylinux_2_28_x86_64.whl\n')
    trust = base / 'trust.sha256'
    trust.write_text(f'# release-tag: t\n{"b" * 64}  new-1.0-cp314-cp314t-manylinux_2_28_x86_64.whl\n')
    proc = subprocess.run(['bash', str(_PACKAGING / 'fetch_wheelhouse.sh'), '--all',
                           '--dest', str(dest), '--trust', str(trust),
                           '--base-url', f'file://{base}/nowhere'],
                          capture_output=True, text=True, timeout=60, check=False,
                          env=_env(base))
    assert proc.returncode != 0
    assert 'fetch into a new folder' in proc.stderr
    assert sums.read_text().startswith('a' * 64)


# --- A-P2-9 -----------------------------------------------------------------

def _source_tree(base: Path, version: str) -> Path:
    src = base / 'src'
    (src / 'unicornviz').mkdir(parents=True)
    (src / 'unicornviz' / '__init__.py').write_text(f"__version__ = '{version}'\n")
    return src


def _release_dry(base: Path, src: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(['bash', str(_PACKAGING / 'release.sh'), '--dry-run',
                           '--formats', 'source', '--dest', str(base / 'dist'),
                           '--source-dir', str(src), *args],
                          capture_output=True, text=True, timeout=60, check=False,
                          env=_env(base))


def test_release_refuses_a_version_other_than_the_trees(base: Path) -> None:
    src = _source_tree(base, '1.0.0-beta.5')
    proc = _release_dry(base, src, '--version', '9.9.9')
    assert proc.returncode != 0
    assert "is not the tree's __version__" in proc.stderr
    assert not (base / 'dist').exists()


def test_release_accepts_the_trees_version(base: Path) -> None:
    src = _source_tree(base, '1.0.0-beta.5')
    assert _release_dry(base, src).returncode == 0
    assert _release_dry(base, src, '--version', 'v1.0.0-beta.5').returncode == 0


def test_release_mismatch_is_a_warning_with_allow_dirty(base: Path) -> None:
    src = _source_tree(base, '1.0.0-beta.5')
    proc = _release_dry(base, src, '--version', '9.9.9', '--allow-dirty')
    assert proc.returncode == 0, proc.stderr
    assert 'WARNING' in proc.stderr


# --- A-P2-10 ----------------------------------------------------------------

def _win_build(base: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(['bash', str(_PACKAGING / 'build_windows_portable.sh'),
                           '--version', '0.0.1-w3test', '--output-dir', str(base / 'out'),
                           *args],
                          capture_output=True, text=True, timeout=30, check=False,
                          env=_env(base))


def test_vlc_installer_needs_a_pinned_sha256(base: Path) -> None:
    vlc = base / 'vlc-3.0.0-win64.exe'
    vlc.write_bytes(b'not really vlc')
    proc = _win_build(base, '--vlc-installer', str(vlc))
    assert proc.returncode != 0
    assert '--vlc-sha256' in proc.stderr
    assert not (base / 'out').exists()  # refused before any work


def test_vlc_installer_with_the_wrong_sha256_is_refused(base: Path) -> None:
    vlc = base / 'vlc-3.0.0-win64.exe'
    vlc.write_bytes(b'not really vlc')
    proc = _win_build(base, '--vlc-installer', str(vlc), '--vlc-sha256', '0' * 64)
    assert proc.returncode != 0
    assert 'does not match' in proc.stderr
    assert not (base / 'out').exists()


def test_windows_build_refuses_an_existing_zip_checksum(base: Path) -> None:
    out = base / 'out'
    out.mkdir()
    stale = out / 'UnicornViz-Portable-0.0.1-w3test-win-x64.zip.sha256'
    stale.write_text('earlier\n')
    proc = _win_build(base)
    assert proc.returncode != 0
    assert 'already exists' in proc.stderr
    assert stale.read_text() == 'earlier\n'
    assert [p.name for p in out.iterdir()] == [stale.name]
