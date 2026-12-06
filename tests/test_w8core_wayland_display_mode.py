"""Runtime display-mode switches on Wayland (control-room audit 2026-11-27, P2-12).

Startup falls back to X11 when the configured mode is multi-head, because
Wayland may ignore window placement.  ``App.set_display_mode()`` had no such
check: a session started in ``single`` on Wayland and switched to span or
mirror got no word that the window could land on the wrong display.  It now
warns (log + operator flash) and still switches.  No window is opened: the
driver query and every SDL window call are faked.
"""
from __future__ import annotations

import logging

import pytest

from unicornviz import app as app_mod
from unicornviz.app import App


class _FakeOverlays:
    def __init__(self) -> None:
        self.flashes: list[str] = []

    def flash_message(self, text: str, seconds: float = 3.0) -> None:
        self.flashes.append(text)

    def resize(self, w: int, h: int) -> None:
        pass


class _FakeCfg:
    def get(self, *keys: str, default: object = None) -> object:
        return default


def _make_app(monkeypatch: pytest.MonkeyPatch, driver: str) -> tuple[App, list[str]]:
    for fn in ('SDL_SetWindowFullscreen', 'SDL_SetWindowBordered',
               'SDL_SetWindowPosition', 'SDL_SetWindowSize', 'SDL_GetWindowSize'):
        monkeypatch.setattr(app_mod.sdl2, fn, lambda *a: 0)
    app = object.__new__(App)
    modes: list[str] = []
    app._current_video_driver = lambda: driver
    app.cfg = _FakeCfg()
    app._display_mode = 'single'
    app._display_index = 0
    app._fullscreen = False
    app._window = None
    app._width, app._height = 1920, 1080
    app._window_width, app._window_height = 1920, 1080
    app._window_origin_x = app._window_origin_y = 0
    app._overlays = _FakeOverlays()
    app._current_effect = app._next_effect = None
    app._webcam_system = app._candy_frame = app._postfx_controller = None
    app._set_multihead_mode = modes.append
    app._set_multihead_index = lambda index: None
    app._log_video_displays = lambda: 1
    app._resolve_display_index = lambda: 0
    app._all_display_bounds = lambda: (0, 0, 3840, 1080)
    app._move_window_to_display = lambda: None
    app._on_resize = lambda w, h: None
    app._primary_active_layout = lambda: (0, 0, 1920, 1080)
    app._sync_window_origin_from_sdl = lambda: None
    app._multihead_mirror_layout = lambda x, y: []
    app._update_render_target_size = lambda: None
    app._rebuild_fbos = lambda: None
    return app, modes


def _wayland_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.levelno == logging.WARNING and 'Wayland' in r.getMessage()]


@pytest.mark.parametrize('mode', ['span_included', 'span_all',
                                  'mirror_included', 'mirror_all'])
def test_multihead_switch_on_wayland_warns_once_and_still_switches(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, mode: str,
) -> None:
    app, modes = _make_app(monkeypatch, 'wayland')
    with caplog.at_level(logging.WARNING, logger=app_mod.log.name):
        assert app.set_display_mode(mode) == mode
    assert modes == [mode]
    assert len(_wayland_warnings(caplog)) == 1
    assert len(app._overlays.flashes) == 1
    flash = app._overlays.flashes[0]
    assert 'Wayland' in flash and 'wrong display' in flash and 'X11' in flash


def test_single_on_wayland_does_not_warn(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    app, modes = _make_app(monkeypatch, 'wayland')
    app._display_mode = 'span_all'
    with caplog.at_level(logging.WARNING, logger=app_mod.log.name):
        assert app.set_display_mode('single') == 'single'
    assert modes == ['single']
    assert _wayland_warnings(caplog) == []
    assert app._overlays.flashes == []


@pytest.mark.parametrize('mode', ['single', 'span_all', 'mirror_all'])
def test_x11_never_warns(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, mode: str,
) -> None:
    app, modes = _make_app(monkeypatch, 'x11')
    with caplog.at_level(logging.WARNING, logger=app_mod.log.name):
        assert app.set_display_mode(mode) == mode
    assert modes == [mode]
    assert _wayland_warnings(caplog) == []
    assert app._overlays.flashes == []


def test_driver_query_before_sdl_init_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_mod.sdl2, 'SDL_GetCurrentVideoDriver', lambda: None)
    assert App._current_video_driver() == ''
    monkeypatch.setattr(app_mod.sdl2, 'SDL_GetCurrentVideoDriver', lambda: b'Wayland')
    assert App._current_video_driver() == 'wayland'
