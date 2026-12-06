"""Raver-mode visuals follow Auto VJ's base preset (audit 2026-09-30 AV-6).

Core set ``_raver_mode_active`` only when Auto VJ's profile was exactly
``'raver'``, so tweaker and a USER mood built on raver or tweaker never got
it, while the drop-in's ping-pong gates already test ``_profile_preset``.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from unicornviz.app import App


def _app(auto_vj) -> App:
    app = App.__new__(App)
    app._auto_vj = auto_vj
    return app


@pytest.mark.parametrize(('profile', 'preset', 'expected'), [
    ('raver', 'raver', True),
    ('tweaker', 'tweaker', True),
    ('user', 'raver', True),
    ('user', 'tweaker', True),
    ('user', 'chill', False),
    ('chill', 'chill', False),
    ('dark', 'dark', False),
])
def test_raver_mode_keys_on_the_base_preset(profile, preset, expected) -> None:
    vj = SimpleNamespace(_profile=profile, _profile_preset=preset)
    assert _app(vj)._auto_vj_raver_mode() is expected


def test_no_auto_vj_means_no_raver_mode() -> None:
    assert _app(None)._auto_vj_raver_mode() is False


def test_auto_vj_without_a_preset_falls_back_to_the_profile() -> None:
    assert _app(SimpleNamespace(_profile='RAVER'))._auto_vj_raver_mode() is True
    assert _app(SimpleNamespace(_profile='user'))._auto_vj_raver_mode() is False
