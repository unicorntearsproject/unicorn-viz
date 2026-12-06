"""Regression tests for ``tools/seat_worktree.sh`` (tools audit 2026-11-25, wave 3).

- The script's own docs must say what it does on the network: it runs
  ``git fetch origin`` and can clone a drop-in from its remote, so it may not
  claim to be offline.
- It must stay shellcheck-clean (it had an unguarded ``rm -rf "$T/$path"``
  and an ``ls | grep`` empty-tree probe).
- The empty-tree probe still treats a ``--no-checkout`` clone as fresh and
  materializes its files.

Fixtures are throwaway repositories under the scratch disk with ``GIT_*``
scrubbed from the environment and a fake ``HOME``; origins are local paths,
so nothing reaches the network.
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
_SCRATCH = Path('/mnt/scratch/unicorn-viz/w3-tools')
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


def _env(base: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    home = base / 'home'
    home.mkdir(exist_ok=True)
    env.update(HOME=str(home), GIT_CONFIG_NOSYSTEM='1',
               UNICORNVIZ_SEATS_DIR=str(base / 'seats'))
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


def _help_text() -> str:
    proc = subprocess.run(['bash', str(_SCRIPT), '--help'], capture_output=True,
                          text=True, timeout=30, check=False,
                          env={k: v for k, v in os.environ.items()
                               if not k.startswith('GIT_')})
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def test_help_does_not_claim_offline_while_the_script_fetches() -> None:
    source = _SCRIPT.read_text()
    assert 'fetch -q origin' in source  # the behavior being documented
    text = _help_text()
    assert '(no network)' not in text
    assert 'git fetch origin' in text
    assert 'Landing work from a seat' in text  # help still covers the whole header


def test_developer_guide_states_the_fetch() -> None:
    guide = (_REPO / 'docs' / 'developer-guide.md').read_text()
    section = guide.split('## Seat Worktrees', 1)[1].split('\n## ', 1)[0]
    assert 'no network' not in section
    assert 'git fetch origin' in section


@pytest.mark.skipif(shutil.which('shellcheck') is None, reason='shellcheck not installed')
def test_script_is_shellcheck_clean() -> None:
    proc = subprocess.run(['shellcheck', str(_SCRIPT)], capture_output=True,
                          text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stdout


def test_empty_no_checkout_tree_is_materialized(base: Path) -> None:
    origin = base / 'origin-fx.git'
    super_origin = base / 'origin-super.git'
    _git(base, base, 'init', '-q', '--bare', str(origin))
    _git(base, base, 'init', '-q', '--bare', str(super_origin))
    work = base / 'fx-work'
    _git(base, base, 'clone', '-q', str(origin), str(work))
    a = _commit(base, work, 'a.txt')
    _git(base, work, 'push', '-q', 'origin', 'main')

    main = base / 'repos' / 'unicorn-viz'
    main.parent.mkdir()
    _git(base, base, 'clone', '-q', str(super_origin), str(main))
    _commit(base, main, 'README.md')
    _git(base, main, 'submodule', 'add', '-q', str(origin), _SUB)
    _git(base, main, 'commit', '-q', '-m', 'pin fx')
    _git(base, main, 'branch', '-q', '-M', 'master')
    _git(base, main, 'push', '-q', 'origin', 'master')

    def seat() -> subprocess.CompletedProcess[str]:
        return subprocess.run(['bash', str(_SCRIPT), 'one'], cwd=main,
                              capture_output=True, text=True, timeout=120,
                              check=False, env=_env(base))

    assert seat().returncode == 0
    sub = base / 'seats' / 'one' / _SUB
    # Leave the clone as an earlier --no-checkout run did: .git only.
    (sub / 'a.txt').unlink()
    assert [p.name for p in sub.iterdir()] == ['.git']

    proc = seat()
    assert proc.returncode == 0, proc.stderr
    assert (sub / 'a.txt').is_file()
    assert _git(base, sub, 'rev-parse', 'HEAD') == a
