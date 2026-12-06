"""Metaballs keeps its shader a plain constant so the GLSL hook can check it.

The ball-array size is written twice (the shader ``#define N`` and
``_MAX_BALLS``); this pins the two together (tools audit B-P2-5).
"""
from __future__ import annotations

import re

from unicornviz.dropins import load_dropin_symbol


def test_shader_ball_count_matches_python_constant() -> None:
    frag = load_dropin_symbol('effects-feature/metaballs.py', '_FRAG')
    max_balls = load_dropin_symbol('effects-feature/metaballs.py', '_MAX_BALLS')
    match = re.search(r'^#define N (\d+)', frag, re.MULTILINE)
    assert match is not None
    assert int(match.group(1)) == max_balls
