"""Regression tests for the training-kit-01 audit P3 fixes (2026-11-25 audit).

- P3-1: torn JSONL lines are counted and warned about, not dropped silently.
- P3-4: the "No tagged rows" scorecard line names what it actually counts
  (rows with both a genre tag and a recommendation).
- P3-9: the live corpus writer no longer raises when its folder cannot be
  made, warns once, and retries at its interval instead of every call.
- P3-10: two weight promotions in the same second keep both archives.
- P3-18: a keystroke-log write failure is logged once, without the entry.
- P3-20: ``--help`` prints usage for three tools that had no parser.
- Sync: every v3 detector name, string selectors included, is in the
  packager's ``_DETECTOR_CONSTANT_DEFAULTS``.

Made-up fixtures only (no training data); no network, audio, GL or sleeps.
"""

from __future__ import annotations

import ast
import datetime
import importlib.util
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_KIT = _ROOT / 'drop-ins' / 'training-kit-01'
_TOOLS = _KIT / 'tools'


def _load(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_PKG = _load(_TOOLS / 'package_training_set.py', 'test_p3avj_package_training_set')
_SCORECARD = _load(_TOOLS / 'session_scorecard.py', 'test_p3avj_session_scorecard')
_PLACEMENT = _load(_TOOLS / 'director_placement.py', 'test_p3avj_director_placement')
_ANALYZE = _load(_TOOLS / 'analyze_autovj_log.py', 'test_p3avj_analyze_autovj_log')
_GEN = _load(_TOOLS / 'gen_bpm_eval_corpus.py', 'test_p3avj_gen_bpm_eval_corpus')
_OWN_WINS = _load(_TOOLS / 'own_wins_family_scorer.py', 'test_p3avj_own_wins')
_PROMOTE = _load(_TOOLS / 'promote_weights.py', 'test_p3avj_promote_weights')
_WRITERS = _load(_KIT / 'corpus_writers.py', 'test_p3avj_corpus_writers')
_KEYS = _load(_KIT / 'keystroke_logger.py', 'test_p3avj_keystroke_logger')

_TORN = '{"a": 1}\n{"b": 2\n\n{"c": 3}\nnot json\n'


def _warnings(caplog: pytest.LogCaptureFixture, text: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records
            if r.levelno == logging.WARNING and text in r.getMessage()]


# --- P3-1: torn lines -------------------------------------------------------

def test_packager_loader_counts_torn_lines(tmp_path: Path,
                                           caplog: pytest.LogCaptureFixture) -> None:
    path = tmp_path / 'sequence-corpus-20990101T000000.jsonl'
    path.write_text(_TORN, encoding='utf-8')
    caplog.set_level(logging.WARNING)
    rows = _PKG._load_jsonl_rows(path)
    assert rows == [{'a': 1}, {'c': 3}]
    hits = _warnings(caplog, 'skipped 2 unparseable line(s)')
    assert len(hits) == 1 and path.name in hits[0].getMessage()


def test_packager_loader_quiet_on_clean_file(tmp_path: Path,
                                             caplog: pytest.LogCaptureFixture) -> None:
    path = tmp_path / 'clean.jsonl'
    path.write_text('{"a": 1}\n\n{"b": 2}\n', encoding='utf-8')
    caplog.set_level(logging.WARNING)
    assert len(_PKG._load_jsonl_rows(path)) == 2
    assert _warnings(caplog, 'unparseable') == []


def test_scorecard_and_placement_loaders_count_torn_lines(
        tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = tmp_path / 'sequence-corpus-20990101T000000.jsonl'
    path.write_text(_TORN, encoding='utf-8')
    caplog.set_level(logging.WARNING)
    assert len(_SCORECARD._load_jsonl(path)) == 2
    assert len(_PLACEMENT._load_sequence_rows(tmp_path)) == 2
    assert len(_ANALYZE._load_entries(path)) == 2
    assert len(_warnings(caplog, 'skipped 2 unparseable line(s)')) == 3


# --- P3-4: tagged-rows wording ----------------------------------------------

def test_no_tagged_rows_line_names_both_fields() -> None:
    rows = [{'track_genre': 'Deep House', 'recommended_profile_key': ''}]
    stats = _PKG._build_recommender_accuracy(rows)
    block = _PKG._format_recommender_accuracy_block(stats)
    line = next(item for item in block if 'No tagged rows' in item)
    assert 'recommended_profile_key' in line


# --- P3-9: live corpus writer -----------------------------------------------

def test_live_writer_unwritable_folder_does_not_raise(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    blocker = tmp_path / 'not-a-dir'
    blocker.write_text('x', encoding='utf-8')
    writer = _WRITERS.LiveCorpusWriter(blocker / 'sub' / 'live.jsonl', True, 1.0)
    clock = [1000.0]
    monkeypatch.setattr(_WRITERS.time, 'monotonic', lambda: clock[0])
    caplog.set_level(logging.DEBUG)

    # New track: a forced write, which fails.
    assert writer.upsert({'track_id': 't1', 'bpm': 120.0}) is False
    # Same track at the same instant, then inside the interval: no attempt.
    assert writer.upsert({'track_id': 't1', 'bpm': 121.0}) is False
    clock[0] += 0.5
    assert writer.flush() is False
    writer.shutdown()                  # forced again: must not raise

    assert len(_warnings(caplog, 'live corpus write failed')) == 1
    attempts = [r for r in caplog.records if 'live corpus write' in r.getMessage()]
    assert len(attempts) == 2          # the first forced write and the shutdown flush


def test_live_writer_recovers_and_rewarns_after_success(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    target = tmp_path / 'later' / 'live.jsonl'
    blocker = tmp_path / 'later'
    blocker.write_text('x', encoding='utf-8')
    writer = _WRITERS.LiveCorpusWriter(target, True, 1.0)
    clock = [1000.0]
    monkeypatch.setattr(_WRITERS.time, 'monotonic', lambda: clock[0])
    caplog.set_level(logging.WARNING)

    assert writer.upsert({'track_id': 't1'}) is False
    blocker.unlink()
    clock[0] += 2.0
    assert writer.flush() is True
    assert json.loads(target.read_text(encoding='utf-8'))['track_id'] == 't1'
    target.unlink()
    target.parent.rmdir()
    blocker.write_text('x', encoding='utf-8')
    assert writer.upsert({'track_id': 't2'}) is False
    assert len(_warnings(caplog, 'live corpus write failed')) == 2


# --- P3-10: same-second promotions ------------------------------------------

class _FrozenDatetime(datetime.datetime):
    @classmethod
    def now(cls, tz: Any = None) -> datetime.datetime:
        return datetime.datetime(2099, 1, 2, 3, 4, 5, tzinfo=tz)


def test_same_second_archives_are_both_kept(tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_PROMOTE.datetime, 'datetime', _FrozenDatetime)
    weights_dir = tmp_path / 'weights'
    weights_dir.mkdir()
    active = weights_dir / 'recommender-weights.json'

    active.write_text('{"weights": {"bpm_fit": 1.0}}', encoding='utf-8')
    first = _PROMOTE._archive_active(weights_dir)
    active.write_text('{"weights": {"bpm_fit": 2.0}}', encoding='utf-8')
    second = _PROMOTE._archive_active(weights_dir)

    assert first is not None and second is not None and first != second
    assert json.loads(first.read_text(encoding='utf-8'))['weights']['bpm_fit'] == 1.0
    assert json.loads(second.read_text(encoding='utf-8'))['weights']['bpm_fit'] == 2.0


# --- P3-18: keystroke log ---------------------------------------------------

class _BrokenFile:
    def write(self, _text: str) -> int:
        raise OSError(28, 'No space left on device')

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


def test_keystroke_write_failure_warns_once_without_entry(
        tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    logger = _KEYS.KeystrokeLogger(True, tmp_path)
    logger._file.close()
    logger._file = _BrokenFile()
    caplog.set_level(logging.DEBUG)

    logger.log_key('Q', 'MadeUpEffect')
    logger.log_midi('cc 7', action='made_up_action')
    logger.log_key('W', 'MadeUpEffect')

    assert len(_warnings(caplog, 'Keystroke log write failed')) == 1
    text = ' '.join(r.getMessage() for r in caplog.records)
    assert 'MadeUpEffect' not in text and 'made_up_action' not in text


# --- P3-20: --help ----------------------------------------------------------

def test_gen_bpm_eval_corpus_help_writes_nothing(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        _GEN._parse_args(['--help'])
    assert exc.value.code == 0
    assert 'output_dir' in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []
    assert _GEN._parse_args([]).output_dir == Path('assets/audio/bpm_eval/seed')
    assert _GEN._parse_args(['x/y']).output_dir == Path('x/y')


def test_analyze_autovj_log_help(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as exc:
        _ANALYZE.main(['prog', '--help'])
    assert exc.value.code == 0
    assert 'usage' in capsys.readouterr().out


def test_analyze_autovj_log_explicit_path_still_works(tmp_path: Path) -> None:
    path = tmp_path / 'autovj-x.jsonl'
    path.write_text('{"action": "mode_transition", "t": 1.0}\n', encoding='utf-8')
    assert _ANALYZE.main(['prog', str(path)]) == 0


def test_own_wins_family_scorer_help(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as exc:
        _OWN_WINS._parse_args(['--help'])
    assert exc.value.code == 0
    assert 'usage' in capsys.readouterr().out


# --- Sync: detector names in the payload fallback ---------------------------

def test_every_detector_name_is_in_the_fallback_dict() -> None:
    tree = ast.parse((_ROOT / 'drop-ins' / 'auto-vj-01' / 'beat_grid.py')
                     .read_text(encoding='utf-8'))
    pattern = re.compile(r'^_(?:V2|V3|TACTUS)_[A-Z0-9_]+$|^_MIN_PROFILE_PRIOR_SIGMA$')
    names = {t.id for node in tree.body if isinstance(node, ast.Assign)
             for t in node.targets if isinstance(t, ast.Name) and pattern.match(t.id)}
    assert names, 'no detector constants found: beat_grid.py layout changed'
    assert sorted(names - set(_PKG._DETECTOR_CONSTANT_DEFAULTS)) == []
