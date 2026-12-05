"""The docs-check hook must be able to fail.

Regression tests for tools audit 2026-11-25, B-P1-1: the hook ran
``check_docs.py --warn-only``, which exits 0 on any error, and pre-commit
hides the output of passing hooks, so 40 standing errors went unseen.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        'check_docs_under_test', _ROOT / 'tools' / 'check_docs.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_hook_does_not_run_in_warn_only_mode() -> None:
    config = (_ROOT / '.pre-commit-config.yaml').read_text(encoding='utf-8')
    entry = next(line for line in config.splitlines() if 'check_docs.py' in line)
    assert '--warn-only' not in entry


def test_a_doc_with_a_broken_link_and_no_metadata_fails(tmp_path, monkeypatch) -> None:
    mod = _load()
    monkeypatch.setattr(mod, 'ROOT', tmp_path)
    monkeypatch.chdir(tmp_path)
    doc = tmp_path / 'docs' / 'planning' / 'scratch.md'
    doc.parent.mkdir(parents=True)
    doc.write_text('# Scratch\n\nSee [the plan](missing.md).\n', encoding='utf-8')

    assert mod.main([str(doc)]) == 1


def test_a_well_formed_doc_passes(tmp_path, monkeypatch) -> None:
    mod = _load()
    monkeypatch.setattr(mod, 'ROOT', tmp_path)
    monkeypatch.chdir(tmp_path)
    doc = tmp_path / 'docs' / 'planning' / 'scratch.md'
    doc.parent.mkdir(parents=True)
    (doc.parent / 'other.md').write_text('# Other\n', encoding='utf-8')
    doc.write_text(
        '# Scratch\n\nOwner: someone\nStatus: draft\nLast updated: 2026-12-05\n\n'
        'See [the other one](other.md).\n', encoding='utf-8')

    assert mod.main([str(doc)]) == 0


def test_generated_scorecards_are_not_held_to_the_metadata_rule() -> None:
    mod = _load()
    assert mod._is_managed_doc(Path('drop-ins/x-01/docs/operations.md')) is True
    assert mod._is_managed_doc(
        Path('drop-ins/x-01/docs/scorecards/latest-scorecard.md')) is False
