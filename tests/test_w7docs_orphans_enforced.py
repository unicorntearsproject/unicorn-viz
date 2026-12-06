"""The docs-check hook rejects docs that no index page links to.

Regression tests for tools audit 2026-11-25, B-P2-1 (remainder): ``--orphans``
only reported unreachable docs, and the hook did not run it, so a new doc
could land without being linked from any index.  ``--fail-on-orphans`` now
fails on them and the hook passes it.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

_REPO = Path(__file__).resolve().parents[1]
_META = 'Owner: someone\nStatus: draft\nLast updated: 2026-12-06\n\n'


def _load(root: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        'w7_check_docs', _REPO / 'tools' / 'check_docs.py')
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, 'ROOT', root)
    monkeypatch.chdir(root)
    return mod


def _doc(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def _tree(root: Path, index_links: str) -> Path:
    """Build a root README -> docs index tree plus one planning doc."""
    _doc(root, 'README.md', '# Root\n\n[Docs](docs/README.md)\n')
    _doc(root, 'docs/README.md', '# Index\n\n' + _META + index_links)
    return _doc(root, 'docs/planning/new-plan.md', '# New plan\n\n' + _META)


def test_an_unlinked_doc_fails_the_check(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    mod = _load(tmp_path, monkeypatch)
    plan = _tree(tmp_path, '- nothing indexed yet\n')

    assert mod.main(['--fail-on-orphans', str(plan)]) == 1
    assert 'docs/planning/new-plan.md: not linked' in capsys.readouterr().out


def test_a_linked_doc_passes(tmp_path: Path,
                             monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load(tmp_path, monkeypatch)
    plan = _tree(tmp_path, '- New plan: [planning/new-plan.md](planning/new-plan.md)\n')

    assert mod.main(['--fail-on-orphans', str(plan)]) == 0


def test_a_doc_reached_through_a_section_index_passes(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load(tmp_path, monkeypatch)
    plan = _tree(tmp_path, '- Planning index: [planning](planning/README.md)\n')
    _doc(tmp_path, 'docs/planning/README.md',
         '# Planning\n\n' + _META + '- [New plan](new-plan.md)\n')

    assert mod.main(['--fail-on-orphans', str(plan)]) == 0


def test_warn_only_still_downgrades_an_orphan(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load(tmp_path, monkeypatch)
    plan = _tree(tmp_path, '')

    assert mod.main(['--fail-on-orphans', '--warn-only', str(plan)]) == 0


def test_the_hook_enforces_orphans() -> None:
    config = (_REPO / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    entry = next(line for line in config.splitlines() if 'check_docs.py' in line)
    assert '--fail-on-orphans' in entry
