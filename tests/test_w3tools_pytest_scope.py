"""Regression tests for the scoped pytest hook (tools audit 2026-11-25).

B-P2-2: tests were selected by filename tokens only, so a core module whose
tests live in differently named files committed with those tests unselected.
B-P2-3: the hook never fired for ``.sh`` / ``.ps1`` / ``.json`` / ``.yml``
changes, deletions or submodule pointer bumps.

Selection runs against a synthetic ``tests/`` folder so the outcome does not
depend on which tests the real tree happens to hold.  The git probe runs in a
throwaway repository on the scratch disk with ``GIT_*`` scrubbed and a fake
``HOME``.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
import yaml

_REPO = Path(__file__).resolve().parents[1]
_SCRATCH = Path('/mnt/scratch/unicorn-viz/w3-tools')


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        'w3_pytest_for_changes', _REPO / 'tools' / 'pytest_for_changes.py')
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def scoped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    mod = _load()
    tests = tmp_path / 'tests'
    tests.mkdir()
    files = {
        'test_persistence_roundtrip.py': 'from unicornviz.runtime_state import load\n',
        'test_rs_guard.py': 'import unicornviz.runtime_state as rs\n',
        'test_font_unrelated.py': 'from unicornviz.overlays import Overlays\n',
        'test_from_parent.py': 'from unicornviz.ansi import (\n    loader,\n    font,\n)\n',
        'test_bootstrap.py': "LIB = ROOT / 'tools' / 'install' / 'lib.sh'\n",
        'test_seat.py': "S = ROOT / 'tools' / 'seat_worktree.sh'\n",
    }
    for name, text in files.items():
        (tests / name).write_text(text)
    for i in range(10):  # enough files that "test" style tokens are not distinctive
        (tests / f'test_filler_{i}.py').write_text('x = 1\n')
    monkeypatch.setattr(mod, 'TESTS', tests)
    return mod


def test_core_module_selects_tests_that_import_it(scoped: ModuleType) -> None:
    got = scoped.select(['unicornviz/runtime_state.py'])
    assert got is not None
    assert 'tests/test_persistence_roundtrip.py' in got
    assert 'tests/test_rs_guard.py' in got
    assert 'tests/test_font_unrelated.py' not in got


def test_from_parent_import_list_counts(scoped: ModuleType) -> None:
    got = scoped.select(['unicornviz/ansi/font.py'])
    assert got is not None
    assert 'tests/test_from_parent.py' in got


def test_core_module_no_test_covers_runs_full_suite(scoped: ModuleType) -> None:
    assert scoped.select(['unicornviz/safe_store.py']) is None


def test_effect_with_no_test_keeps_the_scoped_pass(scoped: ModuleType) -> None:
    assert scoped.select(['unicornviz/effects/plasma_w3.py']) == []


def test_shell_script_selects_tests_that_name_it(scoped: ModuleType) -> None:
    assert scoped.select(['tools/install/lib.sh']) == ['tests/test_bootstrap.py']
    assert scoped.select(['tools/seat_worktree.sh']) == ['tests/test_seat.py']


def test_staged_broad_forces_full_suite(scoped: ModuleType) -> None:
    assert scoped.select(['tools/seat_worktree.sh'], staged_broad=True) is None


def test_hook_fires_for_shell_and_always_runs() -> None:
    cfg = yaml.safe_load((_REPO / '.pre-commit-config.yaml').read_text())
    hooks = {h['id']: h for r in cfg['repos'] for h in r['hooks']}
    hook = hooks['pytest-scoped']
    pattern = re.compile(hook['files'])
    for path in ('tools/install/lib.sh', 'tools/install_windows.ps1',
                 'tools/packaging/ft-patched/recipe.json', '.github/x.yml',
                 'unicornviz/app.py', 'pyproject.toml'):
        assert pattern.search(path), path
    assert hook.get('always_run') is True


# -- the index probe ---------------------------------------------------------

@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    for key in list(os.environ):
        if key.startswith('GIT_'):
            monkeypatch.delenv(key)
    if _SCRATCH.parent.is_dir():
        _SCRATCH.mkdir(exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix='scope-', dir=_SCRATCH)).resolve()
        assert root.parent == _SCRATCH
    else:
        root = tmp_path
    home = root / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    work = root / 'work'
    work.mkdir()
    _git(work, 'init', '-q')
    (work / 'a.txt').write_text('a\n')
    (work / 'b.txt').write_text('b\n')
    _git(work, 'add', '.')
    _git(work, 'commit', '-q', '-m', 'base')
    yield work
    if root != tmp_path:
        shutil.rmtree(root)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'user.name=f', '-c', 'user.email=f@example.invalid',
                    '-c', 'commit.gpgsign=false', '-C', str(cwd), *args],
                   check=True, capture_output=True, timeout=60)


def test_staged_probe_sees_modifications_as_narrow(
        repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load()
    monkeypatch.setattr(mod, 'REPO', repo)
    (repo / 'a.txt').write_text('changed\n')
    _git(repo, 'add', 'a.txt')
    assert mod._staged_broad() is False


def test_staged_probe_sees_a_deletion(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load()
    monkeypatch.setattr(mod, 'REPO', repo)
    _git(repo, 'rm', '-q', 'b.txt')
    assert mod._staged_broad() is True


def test_staged_probe_sees_a_submodule_bump(
        repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load()
    monkeypatch.setattr(mod, 'REPO', repo)
    sha = '1' * 40
    _git(repo, 'update-index', '--add', '--cacheinfo', f'160000,{sha},drop-ins/x')
    assert mod._staged_broad() is True
