"""Regression tests for tools audit 2026-11-25 release P2s (wave 6).

- A-P2-8: ``stage_payload.sh --wheelhouse`` trusted the wheel folder's own
  ``SHA256SUMS``, so a wheel dropped there with a matching line shipped.  It
  must also be listed in, and match, the committed trust file.
- A-P2-9 (remainder): ``release.sh``'s clean-tree guard skipped
  ``config.dist.toml``, ``images/`` and ``drop-ins/``, and nothing checked
  that ``HEAD`` stayed put between staging and publishing.

Everything runs in throwaway git repos on the scratch disk with ``GIT_*``
scrubbed and a fake ``HOME``; the real ``stage_payload.sh`` is replaced by a
stub for the ``HEAD`` test, so nothing real is staged, built or published.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_PACKAGING = _ROOT / 'tools' / 'packaging'
_SCRATCH = Path('/mnt/scratch/unicorn-viz/w6-tools')
_VERSION = '0.9.1'
_LIN = 'a-1.0-cp314-cp314t-manylinux_2_28_x86_64.whl'


@pytest.fixture
def base(tmp_path: Path) -> Iterator[Path]:
    """A fresh fixture root: on the scratch disk when present, else tmp_path."""
    if _SCRATCH.parent.is_dir():
        _SCRATCH.mkdir(exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix='release-', dir=_SCRATCH)).resolve()
        assert root.parent == _SCRATCH
        yield root
        shutil.rmtree(root)
    else:
        yield tmp_path


def _env(base: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    (base / 'home').mkdir(exist_ok=True)
    # python3 on PATH is the project venv's, never the system interpreter.
    bindir = base / 'bin'
    bindir.mkdir(exist_ok=True)
    if not (bindir / 'python3').exists():
        (bindir / 'python3').symlink_to(sys.executable)
    (base / 'tmp').mkdir(exist_ok=True)  # release.sh's build scratch, not /tmp
    env.update(HOME=str(base / 'home'), GIT_CONFIG_NOSYSTEM='1', TMPDIR=str(base / 'tmp'),
               PATH=f'{bindir}{os.pathsep}{env["PATH"]}')
    return env


def _git(base: Path, repo: Path, *args: str) -> None:
    subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t',
                    '-c', 'commit.gpgsign=false', '-c', 'protocol.file.allow=always', *args],
                   check=True, capture_output=True, env=_env(base))


# --- A-P2-8 -----------------------------------------------------------------

def _payload_source(base: Path) -> Path:
    src = base / 'src'
    (src / 'unicornviz').mkdir(parents=True)
    (src / 'assets').mkdir()
    for f in ('config.full.example.toml', 'requirements.txt', 'pyproject.toml', 'README.md'):
        (src / f).write_text('x\n')
    return src


def _wheelhouse(base: Path) -> Path:
    """A wheel folder whose own SHA256SUMS lists and matches its one wheel."""
    wh = base / 'wh'
    wh.mkdir()
    (wh / _LIN).write_bytes(b'wheel bytes')
    (wh / 'SHA256SUMS').write_text(f'{hashlib.sha256(b"wheel bytes").hexdigest()}  {_LIN}\n')
    return wh


def _stage(base: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ['bash', str(_PACKAGING / 'stage_payload.sh'), '--source-dir', str(_payload_source(base)),
         '--dest', str(base / 'out'), '--wheelhouse', str(_wheelhouse(base)), *extra],
        capture_output=True, text=True, timeout=60, check=False, env=_env(base))


def _staged(base: Path) -> set[str]:
    return {p.name for p in (base / 'out' / 'wheelhouse').glob('*.whl')}


def test_a_wheel_missing_from_the_committed_trust_file_fails_the_stage(base: Path) -> None:
    # Default trust file: the committed wheelhouse-cp314t.sha256, which does
    # not list this hand-dropped wheel even though the folder's sums do.
    proc = _stage(base)
    assert proc.returncode != 0
    assert 'not listed in the trust file' in proc.stderr
    assert not _staged(base)


def test_a_wheel_that_mismatches_the_trust_file_fails_the_stage(base: Path) -> None:
    trust = base / 'trust.sha256'
    trust.write_text(f'# release-tag: t\n{"0" * 64}  {_LIN}\n')
    proc = _stage(base, '--trust', str(trust))
    assert proc.returncode != 0
    assert 'does not match the trust file' in proc.stderr
    assert not _staged(base)


def test_a_wheel_listed_in_the_trust_file_stages(base: Path) -> None:
    trust = base / 'trust.sha256'
    trust.write_text(f'# release-tag: t\n{hashlib.sha256(b"wheel bytes").hexdigest()}  {_LIN}\n')
    proc = _stage(base, '--trust', str(trust))
    assert proc.returncode == 0, proc.stderr
    assert _staged(base) == {_LIN}


def test_a_missing_trust_file_fails_the_stage(base: Path) -> None:
    proc = _stage(base, '--trust', str(base / 'nope.sha256'))
    assert proc.returncode != 0
    assert 'no such file' in proc.stderr


# --- A-P2-9 -----------------------------------------------------------------

def _release_repo(base: Path) -> Path:
    """A committed source tree with every member the clean-tree guard covers."""
    src = base / 'src'
    (src / 'unicornviz').mkdir(parents=True)
    (src / 'unicornviz' / '__init__.py').write_text(f"__version__ = '{_VERSION}'\n")
    (src / 'images').mkdir()
    (src / 'images' / 'a.png').write_bytes(b'png')
    (src / 'config.dist.toml').write_text('[x]\n')
    (src / 'drop-ins' / 'plain-01').mkdir(parents=True)
    (src / 'drop-ins' / 'plain-01' / 'mod.py').write_text('x = 1\n')
    _git(base, src, 'init', '-q')
    _git(base, src, 'add', '.')
    _git(base, src, 'commit', '-qm', 'init')
    return src


def _release(base: Path, src: Path, *args: str,
             packaging: Path = _PACKAGING) -> subprocess.CompletedProcess[str]:
    return subprocess.run(['bash', str(packaging / 'release.sh'), '--formats', 'source',
                           '--dest', str(base / 'dist'), '--source-dir', str(src), *args],
                          capture_output=True, text=True, timeout=60, check=False,
                          env=_env(base))


def test_a_clean_tree_passes_the_guard(base: Path) -> None:
    src = _release_repo(base)
    proc = _release(base, src, '--dry-run')
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize('member', ['config.dist.toml', 'images/a.png', 'drop-ins/plain-01/mod.py'])
def test_the_guard_covers_dist_config_images_and_drop_ins(base: Path, member: str) -> None:
    src = _release_repo(base)
    (src / member).write_bytes(b'edited\n')
    proc = _release(base, src, '--dry-run')
    assert proc.returncode != 0
    assert 'uncommitted changes' in proc.stderr
    assert member in proc.stderr


def test_the_guard_catches_a_drop_in_submodule_off_its_pin(base: Path) -> None:
    sub = base / 'sub-origin'
    sub.mkdir()
    (sub / 'mod.py').write_text('x = 1\n')
    _git(base, sub, 'init', '-q')
    _git(base, sub, 'add', '.')
    _git(base, sub, 'commit', '-qm', 'init')
    src = _release_repo(base)
    _git(base, src, 'submodule', '-q', 'add', str(sub), 'drop-ins/sub-01')
    _git(base, src, 'commit', '-qm', 'add submodule')
    assert _release(base, src, '--dry-run').returncode == 0
    # A new commit checked out in the submodule but not pinned by the parent.
    checkout = src / 'drop-ins' / 'sub-01'
    (checkout / 'mod.py').write_text('x = 2\n')
    _git(base, checkout, 'commit', '-qam', 'unpinned')
    proc = _release(base, src, '--dry-run')
    assert proc.returncode != 0
    assert 'drop-ins/sub-01' in proc.stderr


def _stub_packaging(base: Path, stage_body: str) -> Path:
    """A copy of release.sh beside a stub stage_payload.sh (and the real manifest.py)."""
    pkg = base / 'stub-tools' / 'tools' / 'packaging'
    pkg.mkdir(parents=True)
    shutil.copy2(_PACKAGING / 'release.sh', pkg / 'release.sh')
    shutil.copy2(_PACKAGING / 'manifest.py', pkg / 'manifest.py')
    stub = pkg / 'stage_payload.sh'
    stub.write_text('#!/usr/bin/env bash\nset -Eeuo pipefail\n'
                    'while [[ $# -gt 0 ]]; do case "$1" in\n'
                    '  --source-dir) SRC="$2"; shift 2 ;;\n'
                    '  --dest) DEST="$2"; shift 2 ;;\n'
                    '  *) shift ;;\nesac; done\n'
                    'mkdir -p "$DEST/unicornviz"; echo x > "$DEST/unicornviz/x.py"\n'
                    + stage_body + '\necho "$DEST"\n')
    stub.chmod(0o755)
    return pkg


def test_a_commit_landing_mid_build_publishes_nothing(base: Path) -> None:
    src = _release_repo(base)
    # Another seat commits while the payload is being staged.
    pkg = _stub_packaging(base, 'git -C "$SRC" -c user.name=t -c user.email=t@t '
                                '-c commit.gpgsign=false commit -q --allow-empty -m mid-build')
    proc = _release(base, src, packaging=pkg)
    assert proc.returncode != 0
    assert 'HEAD moved during the build' in proc.stderr
    out = base / 'dist' / _VERSION
    assert not out.exists() or not any(out.iterdir())
    assert not (base / 'dist' / 'manifest.json').exists()


def test_an_edit_landing_mid_build_publishes_nothing(base: Path) -> None:
    src = _release_repo(base)
    pkg = _stub_packaging(base, 'echo edited > "$SRC/config.dist.toml"')
    proc = _release(base, src, packaging=pkg)
    assert proc.returncode != 0
    assert 'uncommitted changes' in proc.stderr
    out = base / 'dist' / _VERSION
    assert not out.exists() or not any(out.iterdir())


def test_a_quiet_tree_still_publishes(base: Path) -> None:
    src = _release_repo(base)
    pkg = _stub_packaging(base, ':')
    proc = _release(base, src, packaging=pkg)
    assert proc.returncode == 0, proc.stderr
    assert (base / 'dist' / _VERSION / f'unicorn-viz-{_VERSION}.tar.gz').is_file()
    assert (base / 'dist' / 'manifest.json').is_file()
