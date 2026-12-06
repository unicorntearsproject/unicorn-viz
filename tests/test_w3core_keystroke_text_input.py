"""Typed text never reaches the keystroke log (training-kit audit P2-10).

The training-kit keystroke logger drops key events while its
``text_input_active`` callable returns True.  Core must pass one that is True
whenever a text field on the main window has the keyboard: SDL_TEXTINPUT
handlers (banner, CTA, config editor text rows) and the key-driven searches
and preset naming.  A fake logger class; no drop-in, no SDL window.
"""
from __future__ import annotations

from unittest.mock import patch

import unicornviz.app as app_mod
from unicornviz.hotkeys import HotkeyHandler


class _FakeLogger:
    def __init__(self, enabled: bool, logs_dir=None, *, text_input_active=None) -> None:
        self.enabled = enabled
        self.text_input_active = text_input_active


class _Cfg:
    def __init__(self, enabled: bool) -> None:
        self._enabled = enabled

    def get(self, *keys, default=None):
        return {'enabled': self._enabled} if keys == ('keystrokes',) else default


def _app(enabled: bool = True):
    a = app_mod.App.__new__(app_mod.App)
    a.cfg = _Cfg(enabled)
    a._text_input_handlers = {}
    a._keystroke_logger = None
    return a


def _logger_for(a) -> _FakeLogger:
    with patch.object(app_mod, '_load_keystroke_logger_class', lambda: _FakeLogger):
        a._create_keystroke_logger()
    return a._keystroke_logger


def test_logger_gets_a_text_input_callable() -> None:
    logger = _logger_for(_app())
    assert isinstance(logger, _FakeLogger) and logger.enabled
    assert callable(logger.text_input_active)


def test_callable_follows_text_input_handlers() -> None:
    a = _app()
    probe = _logger_for(a).text_input_active
    assert probe() is False
    a.register_text_input_handler('banner', lambda text: None)
    assert probe() is True
    a.unregister_text_input_handler('banner')
    assert probe() is False


def test_config_editor_text_row_counts() -> None:
    a = _app()
    probe = _logger_for(a).text_input_active
    a._ce_text_input_on = True
    assert probe() is True


def test_key_driven_searches_and_preset_naming_count() -> None:
    a = _app()
    probe = _logger_for(a).text_input_active

    class _Overlays:
        presets_visible = False
        presets_name_mode = False

    hk = HotkeyHandler.__new__(HotkeyHandler)
    hk._overlays = _Overlays()
    hk._effects_browser_search_mode = False
    hk._projectm_search_mode = False
    a._hotkeys = hk
    assert probe() is False
    hk._projectm_search_mode = True
    assert probe() is True
    hk._projectm_search_mode = False
    hk._effects_browser_search_mode = True
    assert probe() is True
    hk._effects_browser_search_mode = False
    hk._overlays.presets_visible = hk._overlays.presets_name_mode = True
    assert probe() is True


def test_no_logger_when_disabled_or_drop_in_absent() -> None:
    a = _app(enabled=False)
    assert _logger_for(a) is None

    def _missing():
        raise FileNotFoundError('training-kit-01 absent')

    b = _app()
    with patch.object(app_mod, '_load_keystroke_logger_class', _missing):
        b._create_keystroke_logger()
    assert b._keystroke_logger is None

