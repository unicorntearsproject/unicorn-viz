"""Regression tests for ``tools/seat_worktree.sh`` (tools audit 2026-11-25).

A-P2-1: re-running the script for a seat must never move a drop-in branch
that carries commits its pinned commit does not contain (a seat's unpushed
or not-yet-bumped drop-in work).  A-P2-2: a ``GIT_DIR`` / ``GIT_WORK_TREE``
leaked into the environment (as from a hook) must not redirect the script
at another repository.

Every repository here is a throwaway fixture: a bare "origin" for the
superproject and one for a drop-in, a main checkout with the drop-in as a
submodule, and seats created by the real script.  No network.  The test's
own environment is scrubbed of ``GIT_*`` (a leaked ``GIT_DIR`` in a test is
how the shared repository was once damaged) and ``HOME`` is the fixture's.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[1]
_SCRIPT = _REPO / 'tools' / 'seat_worktree.sh'
_SCRATCH = Path('/mnt/scratch/unicorn-viz/tools-fix')
_SUB = 'drop-ins/fx-01'
_GIT_ID = ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid',
           '-c', 'init.defaultBranch=main', '-c', 'protocol.file.allow=always',
           '-c', 'commit.gpgsign=false']


@pytest.fixture
def base(tmp_path: Path) -> Iterator[Path]:
    """A fresh fixture root: on the scratch disk when present, else tmp_path."""
    if _SCRATCH.parent.is_dir():
        _SCRATCH.mkdir(exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix='seat-', dir=_SCRATCH)).resolve()
        assert root.parent == _SCRATCH
        yield root
        shutil.rmtree(root)
    else:
        yield tmp_path


def _env(base: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    home = base / 'home'
    home.mkdir(exist_ok=True)
    env.update(HOME=str(home), GIT_CONFIG_NOSYSTEM='1',
               UNICORNVIZ_SEATS_DIR=str(base / 'seats'))
    env.update(extra)
    return env


def _git(base: Path, cwd: Path, *args: str) -> str:
    proc = subprocess.run(['git', *_GIT_ID, '-C', str(cwd), *args],
                          capture_output=True, text=True, timeout=60,
                          check=False, env=_env(base))
    assert proc.returncode == 0, f'git {args}: {proc.stderr}'
    return proc.stdout.strip()


def _commit(base: Path, repo: Path, name: str) -> str:
    (repo / name).write_text(f'{name}\n')
    _git(base, repo, 'add', name)
    _git(base, repo, 'commit', '-q', '-m', name)
    return _git(base, repo, 'rev-parse', 'HEAD')


def _seat(base: Path, main: Path, name: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(['bash', str(_SCRIPT), name], cwd=main,
                          capture_output=True, text=True, timeout=120,
                          check=False, env=_env(base, **env))


def _build(base: Path) -> tuple[Path, str, str]:
    """Origins + main checkout; the drop-in is pinned at A, origin has A..B."""
    dropin_origin = base / 'origin-fx.git'
    super_origin = base / 'origin-super.git'
    _git(base, base, 'init', '-q', '--bare', str(dropin_origin))
    _git(base, base, 'init', '-q', '--bare', str(super_origin))

    work = base / 'fx-work'
    _git(base, base, 'clone', '-q', str(dropin_origin), str(work))
    a = _commit(base, work, 'a.txt')
    b = _commit(base, work, 'b.txt')
    _git(base, work, 'push', '-q', 'origin', 'main')

    main = base / 'repos' / 'unicorn-viz'
    main.parent.mkdir()
    _git(base, base, 'clone', '-q', str(super_origin), str(main))
    _commit(base, main, 'README.md')
    _git(base, main, 'submodule', 'add', '-q', str(dropin_origin), _SUB)
    _git(base, main / _SUB, 'checkout', '-q', a)
    _git(base, main / _SUB, 'checkout', '-q', '-B', 'main', a)
    _git(base, main, 'add', _SUB, '.gitmodules')
    _git(base, main, 'commit', '-q', '-m', 'pin fx at A')
    _git(base, main, 'branch', '-q', '-M', 'master')
    _git(base, main, 'push', '-q', 'origin', 'master')
    return main, a, b


def test_fresh_seat_gets_the_pin_on_a_branch(base: Path) -> None:
    main, a, _b = _build(base)
    proc = _seat(base, main, 'one')
    assert proc.returncode == 0, proc.stderr
    sub = base / 'seats' / 'one' / _SUB
    assert _git(base, sub, 'rev-parse', 'HEAD') == a
    assert _git(base, sub, 'symbolic-ref', '--short', 'HEAD') == 'main'
    assert (sub / 'a.txt').is_file() and not (sub / 'b.txt').exists()


def test_rerun_keeps_a_dropin_branch_that_is_ahead_of_its_pin(base: Path) -> None:
    main, a, _b = _build(base)
    assert _seat(base, main, 'two').returncode == 0
    sub = base / 'seats' / 'two' / _SUB
    work = _commit(base, sub, 'unpushed.txt')   # seat's drop-in work, not bumped

    proc = _seat(base, main, 'two')
    assert proc.returncode == 0, proc.stderr
    assert _git(base, sub, 'rev-parse', 'refs/heads/main') == work
    assert _git(base, sub, 'rev-parse', 'HEAD') == work
    assert (sub / 'unpushed.txt').is_file()
    assert 'left as is' in proc.stderr
    assert _git(base, sub, 'rev-parse', 'HEAD~1') == a


def test_rerun_fast_forwards_a_branch_behind_a_bumped_pin(base: Path) -> None:
    main, a, b = _build(base)
    assert _seat(base, main, 'three').returncode == 0
    seat = base / 'seats' / 'three'
    sub = seat / _SUB
    assert _git(base, sub, 'rev-parse', 'HEAD') == a
    # The seat bumps the pointer to B (already in the shared object store).
    _git(base, seat, 'update-index', '--cacheinfo', f'160000,{b},{_SUB}')
    _git(base, seat, 'commit', '-q', '-m', 'bump fx to B')

    proc = _seat(base, main, 'three')
    assert proc.returncode == 0, proc.stderr
    assert _git(base, sub, 'rev-parse', 'refs/heads/main') == b
    assert _git(base, sub, 'symbolic-ref', '--short', 'HEAD') == 'main'
    assert (sub / 'b.txt').is_file()


def test_leaked_git_dir_does_not_redirect_the_script(base: Path) -> None:
    main, a, _b = _build(base)
    decoy = base / 'decoy'
    _git(base, base, 'init', '-q', str(decoy))
    _commit(base, decoy, 'decoy.txt')
    refs_before = _git(base, decoy, 'for-each-ref')
    config_before = (decoy / '.git' / 'config').read_bytes()

    proc = _seat(base, main, 'four', GIT_DIR=str(decoy / '.git'),
                 GIT_WORK_TREE=str(decoy), GIT_INDEX_FILE=str(decoy / '.git' / 'index'))
    assert proc.returncode == 0, proc.stderr
    assert _git(base, base / 'seats' / 'four' / _SUB, 'rev-parse', 'HEAD') == a
    assert _git(base, decoy, 'for-each-ref') == refs_before
    assert (decoy / '.git' / 'config').read_bytes() == config_before
    assert not (decoy / '.git' / 'shallow').exists()
    assert _git(base, decoy, 'worktree', 'list').count('\n') == 0
