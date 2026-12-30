"""tools/effect_bench.py: effect loading and the synthetic track (no GL)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'effect_bench.py'


@pytest.fixture(scope='module')
def bench() -> Any:
    pytest.importorskip('moderngl')
    spec = importlib.util.spec_from_file_location('effect_bench', TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_load_finds_the_effect_and_not_its_base(bench: Any, tmp_path: Path) -> None:
    good = tmp_path / 'thing.py'
    good.write_text(
        'from unicornviz.effects.base import BaseEffect\n'
        "class Thing(BaseEffect):\n    NAME = 'Thing'\n"
    )
    assert bench.load(good).NAME == 'Thing'
    empty = tmp_path / 'empty.py'
    empty.write_text('from unicornviz.effects.base import BaseEffect\n')
    with pytest.raises(ValueError, match='no effect'):
        bench.load(empty)


def test_song_keeps_time_and_stays_in_range(bench: Any) -> None:
    song, beats = bench.Song(), 0
    for _ in range(30 * 20):
        a = song.step(1 / 30)
        beats += int(a.beat)
        for level in (a.bass_n, a.mid_n, a.treble_n, a.bands.max()):
            assert 0.0 <= level <= 1.2
    assert beats == pytest.approx(126 / 60 * 20, abs=1)
