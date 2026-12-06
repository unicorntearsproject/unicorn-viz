"""Regression tests for ``tools/check_docs.py`` (tools audit 2026-11-25, B-P2-1).

``docs/adr/`` and top-level ``docs/*.md`` were exempt from the metadata rule,
and nothing could tell that a doc was unreachable from any index.  The
metadata scope now covers both; ``--orphans`` reports unreachable docs
without changing the exit code (the tree has standing orphans).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

_REPO = Path(__file__).resolve().parents[1]
_META = 'Owner: someone\nStatus: draft\nLast updated: 2026-12-05\n\n'


def _load(root: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        'w3_check_docs', _REPO / 'tools' / 'check_docs.py')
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


@pytest.mark.parametrize('rel', ['docs/adr/new-decision.md', 'docs/new-guide.md'])
def test_adr_and_top_level_docs_need_metadata(
        rel: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load(tmp_path, monkeypatch)
    bare = _doc(tmp_path, rel, '# Title\n\nBody.\n')
    assert mod.main([str(bare)]) == 1
    bare.write_text('# Title\n\n' + _META + 'Body.\n', encoding='utf-8')
    assert mod.main([str(bare)]) == 0


def test_nested_unmanaged_doc_is_unchanged(tmp_path: Path,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load(tmp_path, monkeypatch)
    doc = _doc(tmp_path, 'docs/midi/README.md', '# MIDI\n')
    assert mod.main([str(doc)]) == 0


def test_orphans_are_reported_without_failing(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    mod = _load(tmp_path, monkeypatch)
    _doc(tmp_path, 'README.md', '# Root\n\n[docs](docs/README.md)\n')
    _doc(tmp_path, 'docs/README.md', '# Index\n\n' + _META + '[guide](guide.md)\n')
    _doc(tmp_path, 'docs/guide.md', '# Guide\n\n' + _META)
    _doc(tmp_path, 'docs/lost.md', '# Lost\n\n' + _META)

    assert mod._orphans() == ['docs/lost.md']
    assert mod.main(['--orphans', '--full']) == 0
    out = capsys.readouterr().out
    assert 'docs/lost.md' in out and 'docs/guide.md' not in out
