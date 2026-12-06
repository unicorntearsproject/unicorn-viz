"""The revived beat-tracker bench drivers (tools audit 2026-11-25, B-P2-8/9).

Builds a tiny synthetic corpus (click tracks at known tempos, written as
16-bit WAV with the stdlib ``wave`` module, pre-decoded with
``prepare_pcm.py``) and runs every driver's ``main`` against it with a fake
external-tracker adapter, a fake "not installed" adapter and the shipped
detector.  Checks that ``--corpus`` is required, output lands at ``--out``,
the committed results are never touched, writing into the bench folder is
refused without ``--update-committed-results``, a missing tracker is
reported and skipped, and every output records the detector version and
the auto-vj-01 commit.
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import re
import wave
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pytest

_REPO = Path(__file__).resolve().parents[1]
_BENCH = _REPO / 'tools' / 'beat-tracker-bench'
_SHIPPED = _REPO / 'drop-ins' / 'auto-vj-01' / 'beat_grid.py'
_SR = 48000
_TRACKS = ((120.0, 'click_120'), (140.0, 'click_140'))
_FAKE_BPM = 123.0

_FAKE_ADAPTER = f'''
class ExternalBeatTracker:
    def warm_up(self, sample_rate):
        self._fed = 0
    def feed(self, block, block_start_s):
        self._fed += 1
    @property
    def bpm(self):
        return {_FAKE_BPM} if self._fed else 0.0
'''
_MISSING_ADAPTER = '''
class ExternalBeatTracker:
    def warm_up(self, sample_rate):
        import w8bench_no_such_tracker_lib  # noqa: F401
'''

pytestmark = pytest.mark.skipif(not _SHIPPED.is_file(), reason='auto-vj-01 not checked out')


def _load(rel: str) -> ModuleType:
    path = _BENCH / rel
    name = 'w8bench_' + re.sub(r'\W', '_', rel)
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _click(bpm: float, seconds: float = 4.0) -> np.ndarray:
    n = int(_SR * seconds)
    pcm = np.zeros(n, dtype=np.float32)
    k = np.arange(960)
    click = (np.exp(-k / 192.0) * np.sin(2 * np.pi * 80.0 * k / _SR)).astype(np.float32)
    for t in np.arange(0.0, seconds, 60.0 / bpm):
        s = int(round(t * _SR))
        e = min(n, s + click.size)
        pcm[s:e] += 0.8 * click[: e - s]
    return pcm


def _snapshot() -> dict[str, str]:
    """Hash of every committed file in the bench folder (results included)."""
    out = {}
    for p in sorted(_BENCH.rglob('*')):
        if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.json', '.csv', '.md'):
            out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


@pytest.fixture(scope='module')
def corpus(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp('corpus')
    with open(root / 'bench_reference_19lists.csv', 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['track_path', 'list', 'owner_resolution_bpm', 'tag_bpm', 'essentia_bpm'])
        for bpm, name in _TRACKS:
            wav = root / f'{name}.wav'
            with wave.open(str(wav), 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(_SR)
                wf.writeframes((_click(bpm) * 32767).astype('<i2').tobytes())
            w.writerow([str(wav), 'synthetic', '', bpm, ''])
    assert _load('prepare_pcm.py').main(
        ['--reference', str(root / 'bench_reference_19lists.csv'), '--corpus', str(root)]) == 0
    return root


@pytest.fixture(scope='module')
def committed() -> dict[str, str]:
    return _snapshot()


@pytest.fixture
def fake_trackers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    bc = _load('bridge_v2.py').bc
    (tmp_path / 'fake.py').write_text(_FAKE_ADAPTER)
    (tmp_path / 'missing.py').write_text(_MISSING_ADAPTER)
    monkeypatch.setattr(bc, 'TRACKER_ADAPTERS',
                        {'fake': tmp_path / 'fake.py', 'missing': tmp_path / 'missing.py'})
    return bc


def _shipped_version() -> str:
    m = re.search(r"^_DETECTOR_VERSION = '([^']+)'", _SHIPPED.read_text(encoding='utf-8'), re.M)
    assert m
    return m.group(1)


def _check_meta(meta: dict[str, Any], choice: str = 'shipped') -> None:
    det = meta['detector']
    assert det['choice'] == choice
    if choice == 'shipped':
        assert det['detector_version'] == _shipped_version()
        assert re.fullmatch(r'[0-9a-f]{40}', det['auto_vj_01_commit'] or '')
    else:
        assert det['detector_version'] == '1.0.0-rc.40'
        assert det['auto_vj_01_commit'] == 'dd03ba3'


_DRIVERS = ['bridge_v2.py', 'batch_311.py', 'onset-prototype/run_bench.py',
            'onset-prototype/run_bench_311.py']


@pytest.mark.parametrize('rel', _DRIVERS)
def test_corpus_is_required(rel: str, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as exc:
        _load(rel).main(['--out', str(tmp_path / 'o.json')])
    assert exc.value.code == 2
    assert '--corpus' in capsys.readouterr().err
    assert not (tmp_path / 'o.json').exists()


@pytest.mark.parametrize('rel', _DRIVERS)
def test_missing_corpus_folder_fails_clearly(rel: str, tmp_path: Path,
                                             caplog: pytest.LogCaptureFixture) -> None:
    rc = _load(rel).main(['--corpus', str(tmp_path / 'nope'), '--out', str(tmp_path / 'o.json')])
    assert rc == 2
    assert 'nope' in caplog.text
    assert not (tmp_path / 'o.json').exists()


@pytest.mark.parametrize('rel', _DRIVERS)
@pytest.mark.parametrize('target', ['results/w8bench_refused.json', 'w8bench_refused.json'])
def test_writing_into_the_bench_folder_is_refused(
        rel: str, target: str, corpus: Path, committed: dict[str, str],
        caplog: pytest.LogCaptureFixture) -> None:
    out = _BENCH / target
    rc = _load(rel).main(['--corpus', str(corpus), '--out', str(out)])
    assert rc == 2
    assert '--update-committed-results' in caplog.text
    assert not out.exists()
    assert _snapshot() == committed


def test_the_flag_allows_the_bench_folder_and_default_is_outside_repo() -> None:
    bc = _load('bridge_v2.py').bc
    target = bc.RESULTS_DIR / 'x.json'
    assert bc.resolve_out(target, 'bridge_v2', allow_committed=True) == target.resolve()
    assert not bc.DEFAULT_OUT_ROOT.is_relative_to(_REPO)


def test_bridge_v2_runs_fake_and_shipped_and_skips_missing(
        corpus: Path, fake_trackers: ModuleType, tmp_path: Path,
        committed: dict[str, str], caplog: pytest.LogCaptureFixture) -> None:
    out = tmp_path / 'sub' / 'bridge.json'
    rc = _load('bridge_v2.py').main(['--corpus', str(corpus), '--out', str(out),
                                     '--trackers', 'detector,fake,missing'])
    assert rc == 0
    data = json.loads(out.read_text())
    _check_meta(data['meta'])
    assert set(data['results']) == {'detector', 'fake'}
    assert 'tracker missing not installed' in data['unavailable']['missing']
    assert 'tracker missing not installed' in caplog.text
    fake = data['results']['fake']
    assert len(fake) == len(_TRACKS)
    for row in fake.values():
        assert row['p50'] == _FAKE_BPM
        assert row['reference_bpm'] in (120.0, 140.0)  # baseline CSV attached
    for row in data['results']['detector'].values():
        assert row['duration_s'] == 4.0 and row['n_ticks'] >= 0
    assert _snapshot() == committed


def test_batch_311_decodes_wav_and_scores(
        corpus: Path, fake_trackers: ModuleType, tmp_path: Path,
        committed: dict[str, str]) -> None:
    out = tmp_path / 'batch.json'
    rc = _load('batch_311.py').main(['--corpus', str(corpus / 'bench_reference_19lists.csv'),
                                     '--out', str(out), '--trackers', 'fake,missing,detector',
                                     '--detector', 'stock'])
    assert rc == 0
    data = json.loads(out.read_text())
    _check_meta(data['meta'], 'stock')
    assert data['skipped'] == []
    assert 'not installed' in data['unavailable']['missing']
    rows = data['results']['fake']
    assert {r['reference_rung'] for r in rows.values()} == {'tag'}
    by_ref = {r['reference_bpm']: r for r in rows.values()}
    assert by_ref[120.0]['acc1'] is True  # 123 is within 4% of 120
    assert by_ref[140.0]['acc1'] is False
    assert set(data['results']['detector']) == set(rows)
    assert _snapshot() == committed


def test_no_runnable_tracker_writes_nothing(corpus: Path, fake_trackers: ModuleType,
                                            tmp_path: Path) -> None:
    out = tmp_path / 'none.json'
    assert _load('bridge_v2.py').main(['--corpus', str(corpus), '--out', str(out),
                                       '--trackers', 'missing']) == 1
    assert not out.exists()


def test_run_bench_records_each_rows_detector(corpus: Path, tmp_path: Path,
                                              committed: dict[str, str]) -> None:
    out = tmp_path / 'rb.json'
    rc = _load('onset-prototype/run_bench.py').main(
        ['--corpus', str(corpus), '--out', str(out), '--rows', 'detector,odf'])
    assert rc == 0
    data = json.loads(out.read_text())
    _check_meta(data['meta'])
    assert data['meta']['rows']['detector']['detector_version'] == _shipped_version()
    assert data['meta']['rows']['odf']['detector_version'] == '1.0.0-rc.40'
    for row, fed in (('detector', 'discrete_events'), ('odf', 'direct_ring')):
        assert len(data['results'][row]) == len(_TRACKS)
        assert {r['fed_by'] for r in data['results'][row].values()} == {fed}
    assert _snapshot() == committed


def test_run_bench_311_with_frozen_detector(corpus: Path, tmp_path: Path,
                                            committed: dict[str, str]) -> None:
    out = tmp_path / 'rb311.json'
    rc = _load('onset-prototype/run_bench_311.py').main(
        ['--corpus', str(corpus), '--out', str(out), '--detector', 'e5'])
    assert rc == 0
    data = json.loads(out.read_text())
    _check_meta(data['meta'], 'e5')
    rows = data['results']['detector']
    assert {r['list'] for r in rows.values()} == {'synthetic'}
    assert len(rows) == len(_TRACKS)
    assert _snapshot() == committed


def test_missing_shipped_detector_fails_clearly(
        corpus: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    mod = _load('onset-prototype/run_bench.py')
    monkeypatch.setitem(mod.bd.DETECTOR_FILES, 'shipped', tmp_path / 'gone' / 'beat_grid.py')
    monkeypatch.delitem(__import__('sys').modules, 'beat_tracker_bench_detector_shipped',
                        raising=False)
    out = tmp_path / 'o.json'
    assert mod.main(['--corpus', str(corpus), '--out', str(out)]) == 2
    assert 'submodule is not checked out' in caplog.text
    assert not out.exists()


def test_compare_reproduces_the_committed_madmom_figures(caplog: pytest.LogCaptureFixture) -> None:
    """SUMMARY.md: madmom 76.1% / 96.1% and v3 seed 1 66.0% / 88.9% on 306 tracks."""
    import logging

    caplog.set_level(logging.INFO)
    rc = _load('compare.py').main([str(_BENCH / 'results' / 'batch_311_madmom.json')])
    assert rc == 0
    lines: dict[str, str] = {}
    for ln in caplog.messages:
        if ln.startswith('batch_311_madmom'):
            lines.setdefault(ln.split()[0], ln)  # the first block: each table on its own
    assert 'n= 306' in lines['batch_311_madmom']
    assert 'Acc1  76.1%' in lines['batch_311_madmom']
    assert 'Acc2s  96.1%' in lines['batch_311_madmom']
    assert 'Acc1  66.0%' in lines['batch_311_madmom:v3_p50_seed1']
    assert 'Acc2s  88.9%' in lines['batch_311_madmom:v3_p50_seed1']
    assert any('on the 306 tracks all tables share' in m for m in caplog.messages)
