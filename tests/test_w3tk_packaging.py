"""Regression tests for package_training_set.py main(): audit 2026-11-25 P2-1, P2-3.

P2-1: a failure midway used to strand a half-filled bucket with no record of
what moved.  P2-3: the live and sequence corpora were each picked as the
newest file, so two sessions could be mixed in one bucket.  Every test runs on
small synthetic corpora in pytest's tmp dir with all path flags sandboxed and
LLM scoring skipped (no network).
"""
from __future__ import annotations

import builtins
import importlib.util
import json
import os
from pathlib import Path

_SCRIPT_PATH = (
    Path(__file__).resolve().parents[1]
    / 'drop-ins' / 'training-kit-01' / 'tools' / 'package_training_set.py'
)
_SPEC = importlib.util.spec_from_file_location('w3tk_package_training_set', _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

_MANIFEST = 'packaging-manifest.json'


def _row(title: str) -> dict:
    return {
        'spotify_track_id': f'id-{title}', 'spotify_title': title,
        'spotify_artist': 'Artist', 'bpm': 124.0, 'bpm_confidence': 0.8,
        'beat_index': 4, 'analysis_generated_at': '2026-11-20T10:00:00',
        'is_playing': True, 'bpm_locked': True,
    }


def _write(path: Path, title: str, mtime: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_row(title)) + '\n', encoding='utf-8')
    os.utime(path, (mtime, mtime))
    return path


def _dirs(tmp_path: Path) -> dict[str, Path]:
    return {name: tmp_path / name for name in ('corpus', 'logs', 'sets', 'training')}


def _argv(d: dict[str, Path], *extra: str, prompt: bool = False) -> list[str]:
    argv = ['package_training_set.py', '--playlist-name', 'p', '--skip-llm-scoring',
            '--corpus-dir', str(d['corpus']), '--logs-dir', str(d['logs']),
            '--sets-root', str(d['sets']), '--training-root', str(d['training'])]
    if not prompt:
        argv.append('--no-prompt')
    return argv + list(extra)


def _buckets(d: dict[str, Path]) -> list[Path]:
    set_dir = d['sets'] / 'p'
    return sorted(p for p in set_dir.iterdir() if p.is_dir()) if set_dir.is_dir() else []


# ---- P2-3: pair corpora by session stamp ------------------------------------


def test_corpora_from_different_sessions_are_not_mixed(tmp_path: Path, monkeypatch) -> None:
    """Session A (both files, older) + session B (live only, newer): the bucket
    must hold A's pair, and B's live corpus must stay behind untouched."""
    d = _dirs(tmp_path)
    a_live = _write(d['corpus'] / 'live-corpus-20261120T100000Z.jsonl', 'A', 1_000_000)
    a_seq = _write(d['corpus'] / 'sequence-corpus-20261120T100000Z.jsonl', 'A', 1_000_000)
    b_live = _write(d['corpus'] / 'live-corpus-20261124T100000Z.jsonl', 'B', 2_000_000)
    monkeypatch.setattr('sys.argv', _argv(d))

    assert _MOD.main() == 0

    (bucket,) = _buckets(d)
    assert (bucket / a_live.name).exists()
    assert (bucket / a_seq.name).exists()
    assert not (bucket / b_live.name).exists()
    assert b_live.exists()  # session B's leftover is not swept
    manifest = json.loads((bucket / _MANIFEST).read_text(encoding='utf-8'))
    assert manifest['session_stamp'] == '20261120T100000'
    assert str(b_live) in manifest['leftovers']


def test_no_matching_pair_refuses_and_moves_nothing(tmp_path: Path, monkeypatch, capsys) -> None:
    d = _dirs(tmp_path)
    live = _write(d['corpus'] / 'live-corpus-20261124T100000Z.jsonl', 'B', 2_000_000)
    seq = _write(d['corpus'] / 'sequence-corpus-20261120T100000Z.jsonl', 'A', 1_000_000)
    monkeypatch.setattr('sys.argv', _argv(d))

    assert _MOD.main() == 1

    assert live.exists() and seq.exists()
    assert _buckets(d) == []
    assert 'session stamp' in capsys.readouterr().out


def test_legacy_unstamped_names_still_package(tmp_path: Path, monkeypatch) -> None:
    """Corpora written before stamped names existed have nothing to pair on;
    the newest of each is still packaged, as before."""
    d = _dirs(tmp_path)
    _write(d['corpus'] / 'live-corpus.jsonl', 'A', 1_000_000)
    _write(d['corpus'] / 'sequence-corpus.jsonl', 'A', 1_000_000)
    monkeypatch.setattr('sys.argv', _argv(d))

    assert _MOD.main() == 0
    (bucket,) = _buckets(d)
    assert (bucket / 'live-corpus.jsonl').exists()


# ---- P2-1: no stranded buckets -------------------------------------------------


def _pair(d: dict[str, Path]) -> tuple[Path, Path]:
    return (
        _write(d['corpus'] / 'live-corpus-20261120T100000Z.jsonl', 'A', 1_000_000),
        _write(d['corpus'] / 'sequence-corpus-20261120T100000Z.jsonl', 'A', 1_000_000),
    )


def test_flattened_log_name_collision_refuses_before_moving(tmp_path: Path, monkeypatch, capsys) -> None:
    """logs/a/b.log and logs/a__b.log flatten to the same bucket name; this
    used to raise after the corpora had already moved."""
    d = _dirs(tmp_path)
    live, seq = _pair(d)
    (d['logs'] / 'a').mkdir(parents=True)
    nested = d['logs'] / 'a' / 'b.log'
    flat = d['logs'] / 'a__b.log'
    nested.write_text('one', encoding='utf-8')
    flat.write_text('two', encoding='utf-8')
    monkeypatch.setattr('sys.argv', _argv(d))

    assert _MOD.main() == 1

    assert live.exists() and seq.exists() and nested.exists() and flat.exists()
    assert _buckets(d) == []
    assert 'a__b.log' in capsys.readouterr().out


def test_closed_stdin_at_notes_prompt_leaves_a_complete_bucket(tmp_path: Path, monkeypatch) -> None:
    """Without --no-prompt and with stdin closed, the notes prompt used to
    raise EOFError after everything had moved: no scorecard, no log line."""
    d = _dirs(tmp_path)
    _pair(d)

    def _eof(_prompt: str = '') -> str:
        raise EOFError

    monkeypatch.setattr(builtins, 'input', _eof)
    monkeypatch.setattr('sys.argv', _argv(d, prompt=True))

    assert _MOD.main() == 0
    (bucket,) = _buckets(d)
    assert (bucket / 'scorecard.md').exists()
    assert (d['training'] / 'SESSION_TRAINING_LOG.md').exists()


def test_failure_after_moves_records_what_moved(tmp_path: Path, monkeypatch, capsys) -> None:
    d = _dirs(tmp_path)
    live, seq = _pair(d)

    def _boom(*_a, **_k):
        raise RuntimeError('scorecard exploded')

    monkeypatch.setattr(_MOD, '_write_scorecard', _boom)
    monkeypatch.setattr('sys.argv', _argv(d))

    assert _MOD.main() == 1

    (bucket,) = _buckets(d)
    manifest = json.loads((bucket / _MANIFEST).read_text(encoding='utf-8'))
    assert manifest['status'] == 'failed'
    assert 'scorecard exploded' in manifest['error']
    moved = {Path(m['dest']).name for m in manifest['moved']}
    assert moved == {live.name, seq.name}
    out = capsys.readouterr().out
    assert 'PACKAGING FAILED' in out
    assert str(bucket / _MANIFEST) in out


def test_successful_run_writes_versioned_complete_manifest(tmp_path: Path, monkeypatch) -> None:
    d = _dirs(tmp_path)
    live, seq = _pair(d)
    monkeypatch.setattr('sys.argv', _argv(d))

    assert _MOD.main() == 0
    (bucket,) = _buckets(d)
    manifest = json.loads((bucket / _MANIFEST).read_text(encoding='utf-8'))
    assert manifest['status'] == 'complete'
    assert manifest['format_version'] == 2
    assert {Path(m['dest']).name for m in manifest['moved']} == {live.name, seq.name}


def test_manifest_never_touches_an_existing_bucket(tmp_path: Path, monkeypatch) -> None:
    """Old buckets (format 1, no manifest) are never touched by a new run."""
    d = _dirs(tmp_path)
    old = d['sets'] / 'p' / '001'
    old.mkdir(parents=True)
    (old / 'scorecard.md').write_text('old', encoding='utf-8')
    _pair(d)
    monkeypatch.setattr('sys.argv', _argv(d))

    assert _MOD.main() == 0
    assert not (old / _MANIFEST).exists()
    assert (old / 'scorecard.md').read_text(encoding='utf-8') == 'old'
    assert (d['sets'] / 'p' / '002' / _MANIFEST).exists()
