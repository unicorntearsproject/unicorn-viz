"""Core audit 2026-11-25, P2-20 and P2-21.

P2-20: five drop-in calls at boot sat outside try/except, so one raise
aborted startup (Drop-In Independence rule 3): the multi-head constructor
and its ``set_vj_api``, the webcam ``start()``, its ``cycle_interval`` cast
and ``set_vj_api``, and the streamer's ``set_vj_api`` / ``start()``.  Each now
degrades to the null controller or to no subsystem.

P2-21: help links ran ``xdg-open`` only, so on Windows every link failed.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

import unicornviz.app as app_mod
from unicornviz._null_controllers import _NullMultiHeadController
from unicornviz.app import App
from unicornviz.config import Config


def _default_cfg() -> Config:
    return Config(Path('tests') / '_missing_config_for_tests.toml')


# ------------------------------------------------------------ multi-head

def test_multihead_constructor_raise_falls_back_to_single_display(monkeypatch) -> None:
    class _Boom:
        def __init__(self, *_a, **_k) -> None:
            raise RuntimeError('xrandr said no')

    monkeypatch.setattr(app_mod, '_load_multihead_controller_class', lambda: _Boom)
    app = App(_default_cfg())
    assert isinstance(app._multihead, _NullMultiHeadController)


def test_multihead_set_vj_api_raise_does_not_abort_boot(monkeypatch) -> None:
    class _Multi:
        """A real (non-null) controller: null behavior, but set_vj_api raises."""

        def __init__(self, cfg, runtime_excludes=None) -> None:
            self._inner = _NullMultiHeadController(cfg)

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def set_vj_api(self, _api) -> None:
            raise RuntimeError('boom')

    monkeypatch.setattr(app_mod, '_load_multihead_controller_class', lambda: _Multi)
    app = App(_default_cfg())
    assert isinstance(app._multihead, _Multi)


# ------------------------------------------------------------ webcam

class _Webcam:
    instances: list['_Webcam'] = []
    fail_start = False
    fail_vj_api = False

    def __init__(self, ctx, width, height, cfg) -> None:
        self.destroyed = 0
        _Webcam.instances.append(self)

    def start(self) -> None:
        if _Webcam.fail_start:
            raise RuntimeError('camera busy')

    def set_vj_api(self, _api) -> None:
        if _Webcam.fail_vj_api:
            raise RuntimeError('boom')

    def handle_key(self, _sym, _mod):
        return False

    def destroy(self) -> None:
        self.destroyed += 1


def _gl_app(monkeypatch, cam_cfg: dict | None = None) -> App:
    """An App ready for _init_moderngl() with no GL and no drop-ins but the webcam."""
    _Webcam.instances.clear()

    def _no_dropin(*_a, **_k):
        raise RuntimeError('drop-in disabled for this test')

    monkeypatch.setattr(app_mod, 'load_dropin_symbol', _no_dropin)
    monkeypatch.setattr(app_mod, 'load_runtime_capability_class', _no_dropin)
    monkeypatch.setattr(app_mod, '_load_webcam_system_class', lambda: _Webcam)
    monkeypatch.setattr(app_mod.moderngl, 'create_context', lambda *a, **k: MagicMock())
    for name in ('_build_present_pipeline', '_build_blend_pipeline',
                 '_build_invert_pipeline', '_build_burst_pipeline'):
        monkeypatch.setattr(App, name, lambda self: None)
    app = App(_default_cfg())
    if cam_cfg is not None:
        real_get = app.cfg.get

        def _get(*keys, default=None):
            if keys == ('webcam',):
                return cam_cfg
            return real_get(*keys, default=default)

        monkeypatch.setattr(app.cfg, 'get', _get)
    return app


@pytest.fixture(autouse=True)
def _reset_webcam_flags():
    _Webcam.fail_start = False
    _Webcam.fail_vj_api = False
    yield


def test_webcam_loads_when_nothing_fails(monkeypatch) -> None:
    app = _gl_app(monkeypatch)
    app._init_moderngl()
    assert isinstance(app._webcam_system, _Webcam)


def test_webcam_start_raise_disables_the_webcam_not_the_boot(monkeypatch) -> None:
    _Webcam.fail_start = True
    app = _gl_app(monkeypatch)
    app._init_moderngl()
    assert app._webcam_system is None
    assert _Webcam.instances[0].destroyed == 1
    assert app._webcam_cycle_interval > 0


def test_webcam_set_vj_api_raise_disables_the_webcam(monkeypatch) -> None:
    _Webcam.fail_vj_api = True
    app = _gl_app(monkeypatch)
    app._init_moderngl()
    assert app._webcam_system is None
    assert _Webcam.instances[0].destroyed == 1
    assert 'webcam' not in dict(app.vj_api.key_handler_items())


def test_bad_webcam_cycle_interval_falls_back_to_effect_duration(monkeypatch) -> None:
    app = _gl_app(monkeypatch, cam_cfg={'cycle_interval': 'fast'})
    app._init_moderngl()
    assert app._webcam_cycle_interval == float(app.cfg.get('demo', 'effect_duration', default=60))
    assert isinstance(app._webcam_system, _Webcam)


# ------------------------------------------------------------ streamer

class _Streamer:
    enabled = True
    auto_start = True
    destination_label = 'test'
    last_error = 'nope'
    fail_vj_api = False
    fail_start = False

    def __init__(self, cfg, width, height) -> None:
        self.destroyed = 0

    def set_vj_api(self, _api) -> None:
        if type(self).fail_vj_api:
            raise RuntimeError('boom')

    def handle_key(self, _sym, _mod):
        return False

    def start(self) -> bool:
        if type(self).fail_start:
            raise RuntimeError('ffmpeg missing')
        return True

    def destroy(self) -> None:
        self.destroyed += 1


def test_streamer_start_raise_does_not_abort_boot(monkeypatch) -> None:
    cls = type('_S', (_Streamer,), {'fail_start': True})
    monkeypatch.setattr(app_mod, '_load_rtmp_streamer_class', lambda: cls)
    app = App(_default_cfg())
    app._init_streamer()
    assert isinstance(app._streamer, cls)        # loaded; only the auto-start failed


def test_streamer_set_vj_api_raise_disables_streaming(monkeypatch) -> None:
    cls = type('_S', (_Streamer,), {'fail_vj_api': True})
    made: list = []
    monkeypatch.setattr(app_mod, '_load_rtmp_streamer_class',
                        lambda: lambda *a: made.append(cls(*a)) or made[-1])
    app = App(_default_cfg())
    app._init_streamer()
    assert app._streamer is None
    assert made[0].destroyed == 1
    assert 'streamer' not in dict(app.vj_api.key_handler_items())


def test_streamer_loads_and_auto_starts(monkeypatch) -> None:
    monkeypatch.setattr(app_mod, '_load_rtmp_streamer_class', lambda: _Streamer)
    app = App(_default_cfg())
    app._init_streamer()
    assert isinstance(app._streamer, _Streamer)
    assert 'streamer' in dict(app.vj_api.key_handler_items())


# ------------------------------------------------------------ P2-21

def test_help_links_use_webbrowser_on_windows(monkeypatch) -> None:
    import webbrowser

    opened: list[str] = []
    monkeypatch.setattr(app_mod.sys, 'platform', 'win32')
    monkeypatch.setattr(webbrowser, 'open', lambda url: opened.append(url) or True)
    popen = MagicMock()
    monkeypatch.setattr(app_mod.subprocess, 'Popen', popen)
    app = App.__new__(App)
    assert app._open_external_url('https://example.invalid/help') is True
    assert opened == ['https://example.invalid/help']
    popen.assert_not_called()


def test_help_links_use_xdg_open_on_linux(monkeypatch) -> None:
    monkeypatch.setattr(app_mod.sys, 'platform', 'linux')
    popen = MagicMock()
    monkeypatch.setattr(app_mod.subprocess, 'Popen', popen)
    app = App.__new__(App)
    assert app._open_external_url('https://example.invalid/help') is True
    assert popen.call_args.args[0] == ['xdg-open', 'https://example.invalid/help']
