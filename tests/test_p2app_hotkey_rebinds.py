"""Core audit 2026-11-25, hotkey P2s: P2-13, P2-14, P2-15, P2-16.

* P2-13: MIDI pads, performance context slots and the context menu replay an
  action's *default* chord.  After a keyboard rebind that chord counted as
  freed (the pad did nothing) or as another action's new key (the pad fired
  that action instead).
* P2-14: rebinds compared the raw SDL modifier word, so NumLock/CapsLock,
  the other Ctrl key or a one-sided Shift defeated them.
* P2-15: one exception in a drop-in key handler unregistered it for the
  session.
* P2-16: Ctrl+Shift+P on an effect with ``prev_preset`` stepped the on-air
  preset instead of opening the show-presets modal.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import sdl2

from unicornviz.app import App
from unicornviz.hotkeys import (
    UNBOUND_CHORD,
    HotkeyHandler,
    normalize_mod,
    translate_override_chord,
)
from unicornviz.runtime_state import RuntimeStateStore

J = (sdl2.SDLK_j, 0)
N = (sdl2.SDLK_n, 0)


# ------------------------------------------------------------------ fakes

class _Cls:
    def __init__(self, name: str) -> None:
        self.NAME = name


class _Playlist:
    mode = 'sequential'
    index = 0
    effects: list = []
    shortcut_effects: list = []

    def go_index(self, idx: int):
        return _Cls(f'go:{idx}')

    def advance(self):
        return _Cls('advance')


class _Audio:
    def get_reactivity(self) -> float:
        return 1.0


class _Overlay:
    help_visible = midi_selector_visible = name_overlay_visible = False
    controller_help_modal_visible = webcam_editor_modal_visible = False
    audio_selector_visible = effects_browser_visible = presets_visible = False
    projectm_manager_visible = context_menu_open = config_editor_open = False
    system_monitor_modal_visible = False

    def __init__(self) -> None:
        self.flashes: list[str] = []

    def flash_message(self, text, *_a, **_k) -> None:
        self.flashes.append(str(text))

    def flash_name(self, *_a, **_k) -> None:
        pass

    def note_help_activity(self) -> None:
        pass


class _VJApi:
    def __init__(self) -> None:
        self.handlers: dict = {}
        self.unregistered: list[str] = []

    def mark_user_action(self, _k: str) -> None:
        pass

    def key_handler_items(self):
        return list(self.handlers.items())

    def unregister_key_handler(self, name: str) -> None:
        self.unregistered.append(name)
        self.handlers.pop(name, None)

    def get_subsystem(self, _name: str):
        return None


class _App:
    auto_vj_controller = None
    _keystroke_logger = None
    current_effect_name = 'x'

    def __init__(self, overrides: dict | None = None, note_actions: dict | None = None,
                 effect=None) -> None:
        self._o = dict(overrides or {})
        self._notes = dict(note_actions or {})
        self.current_effect = effect
        self.vj_api = _VJApi()
        self.gone_to: list[str] = []
        self.randoms = 0
        self.presets_opened = 0
        self.fullscreen_toggled = 0

    def hotkey_overrides(self) -> dict:
        return dict(self._o)

    def midi_action_for_note(self, note: int):
        return self._notes.get(note)

    def fire_midi_action(self, _action: str) -> bool:
        return False

    def goto_effect(self, cls) -> None:
        self.gone_to.append(cls.NAME)

    def toggle_fullscreen(self) -> None:
        self.fullscreen_toggled += 1

    def open_presets(self) -> None:
        self.presets_opened += 1


def _handler(app: _App) -> HotkeyHandler:
    return HotkeyHandler(app, _Playlist(), _Overlay(), _Audio())


def _note(number: int) -> SimpleNamespace:
    return SimpleNamespace(type='note_on', number=number, value=1.0)


# ------------------------------------------------------------ P2-13

def test_midi_pad_still_fires_its_action_after_a_keyboard_rebind() -> None:
    app = _App(overrides={'next': J}, note_actions={60: 'next'})
    _handler(app)._dispatch_midi_event(_note(60))
    assert app.gone_to == ['go:1']                     # next, not swallowed


def test_midi_pad_is_not_redirected_to_the_action_rebound_onto_its_key() -> None:
    # 'random' moved onto N (next's freed default): the 'next' pad must still go next.
    app = _App(overrides={'next': J, 'random': N}, note_actions={60: 'next'})
    h = _handler(app)
    h._playlist.mode = 'sequential'
    h._dispatch_midi_event(_note(60))
    assert app.gone_to == ['go:1']


def test_performance_context_slot_survives_a_keyboard_rebind() -> None:
    app = _App(overrides={'next': J}, note_actions={70: 'context_slot_1'})
    _handler(app)._dispatch_midi_event(_note(70))
    assert app.gone_to == ['go:1']


def test_the_keyboard_rebind_itself_still_frees_the_old_key() -> None:
    app = _App(overrides={'next': J})
    h = _handler(app)
    h.handle(*N)
    assert app.gone_to == []
    h.handle(*J)
    assert app.gone_to == ['go:1']


def test_context_menu_replays_its_chord_without_keyboard_rebinds() -> None:
    calls: list = []

    class _Hotkeys:
        def handle(self, sym, mod, **kwargs) -> None:
            calls.append((sym, mod, kwargs))

    app = App.__new__(App)
    app._overlays = SimpleNamespace(context_menu_entries=[{'sym': sdl2.SDLK_n, 'mod': 0}])
    app._hotkeys = _Hotkeys()
    app._activate_context_menu_entry(0)
    assert calls == [(sdl2.SDLK_n, 0, {'rebindable': False})]


# ------------------------------------------------------------ P2-14

def test_normalize_mod_drops_locks_and_merges_sides() -> None:
    assert normalize_mod(sdl2.KMOD_NUM | sdl2.KMOD_CAPS) == 0
    assert normalize_mod(sdl2.KMOD_LCTRL) == sdl2.KMOD_CTRL
    assert normalize_mod(sdl2.KMOD_RCTRL | sdl2.KMOD_NUM) == sdl2.KMOD_CTRL
    assert normalize_mod(sdl2.KMOD_LSHIFT | sdl2.KMOD_RALT) == sdl2.KMOD_SHIFT | sdl2.KMOD_ALT


def test_numlock_does_not_defeat_a_rebind() -> None:
    ov = {'disable_and_advance': J}
    assert translate_override_chord(sdl2.SDLK_j, sdl2.KMOD_NUM, ov) == (sdl2.SDLK_DELETE, 0)
    assert translate_override_chord(sdl2.SDLK_j, sdl2.KMOD_CAPS, ov) == (sdl2.SDLK_DELETE, 0)
    assert translate_override_chord(sdl2.SDLK_DELETE, sdl2.KMOD_NUM, ov) == UNBOUND_CHORD


def test_override_captured_with_left_ctrl_fires_with_right_ctrl() -> None:
    ov = {'next': (sdl2.SDLK_j, sdl2.KMOD_LCTRL)}
    assert translate_override_chord(sdl2.SDLK_j, sdl2.KMOD_RCTRL, ov) == N


def test_one_sided_shift_matches_a_shift_default() -> None:
    # control_room's default is Shift+M (KMOD_SHIFT, both bits); a real press is LSHIFT.
    ov = {'control_room': (sdl2.SDLK_F8, 0)}
    assert translate_override_chord(sdl2.SDLK_m, sdl2.KMOD_LSHIFT, ov) == UNBOUND_CHORD


def test_unrelated_chord_passes_through_with_its_raw_modifier() -> None:
    ov = {'next': J}
    assert translate_override_chord(sdl2.SDLK_q, sdl2.KMOD_NUM, ov) == (sdl2.SDLK_q, sdl2.KMOD_NUM)


class _CaptureOverlays:
    config_editor_capture_action = 'next'

    def set_config_editor_capture(self, *_a) -> None:
        pass


def _state_app(tmp_path: Path, overrides: dict | None = None) -> App:
    app = App.__new__(App)
    app._runtime_state = RuntimeStateStore(tmp_path / 'state.json')
    app._hotkey_overrides = dict(overrides or {})
    app._overlays = _CaptureOverlays()
    return app


def test_capture_stores_the_chord_not_the_lock_or_side_bits(tmp_path: Path) -> None:
    app = _state_app(tmp_path)
    msg = app.apply_hotkey_capture(sdl2.SDLK_F10, sdl2.KMOD_LALT | sdl2.KMOD_NUM)
    assert 'bound to' in msg
    assert app.hotkey_overrides() == {'next': (sdl2.SDLK_F10, sdl2.KMOD_ALT)}


def test_load_normalizes_rebinds_saved_with_numlock(tmp_path: Path) -> None:
    store = RuntimeStateStore(tmp_path / 'state.json')
    store.set('hotkeys.overrides', {'next': [sdl2.SDLK_F9, sdl2.KMOD_NUM | sdl2.KMOD_LALT]})
    store.save()
    app = App.__new__(App)
    app._runtime_state = RuntimeStateStore(tmp_path / 'state.json')
    assert app._load_hotkey_overrides() == {'next': (sdl2.SDLK_F9, sdl2.KMOD_ALT)}


def test_conflict_detection_sees_through_numlock(tmp_path: Path) -> None:
    app = _state_app(tmp_path)
    # F is fullscreen's default; pressed with NumLock on while rebinding 'next'.
    assert app.hotkey_conflict_for_chord(sdl2.SDLK_f, sdl2.KMOD_NUM,
                                         exclude_action='next') == 'Toggle Fullscreen'


# ------------------------------------------------------------ P2-15

def test_a_raising_key_handler_stays_registered() -> None:
    app = _App()
    seen: list = []

    def flaky(sym, mod):
        seen.append(sym)
        if len(seen) == 1:
            raise RuntimeError('track not loaded yet')
        return True

    app.vj_api.handlers['dropin'] = flaky
    h = _handler(app)
    h.handle(sdl2.SDLK_k, 0)
    h.handle(sdl2.SDLK_k, 0)
    assert app.vj_api.unregistered == []
    assert seen == [sdl2.SDLK_k, sdl2.SDLK_k]


# ------------------------------------------------------------ P2-16

class _PresetEffect:
    parameters: dict = {}

    def __init__(self) -> None:
        self.calls: list[str] = []

    def prev_preset(self) -> str:
        self.calls.append('prev_preset')
        return 'Some Preset'

    def next_preset(self) -> str:
        self.calls.append('next_preset')
        return 'Some Preset'


def test_ctrl_shift_p_opens_presets_on_a_preset_effect() -> None:
    effect = _PresetEffect()
    app = _App(effect=effect)
    _handler(app).handle(sdl2.SDLK_p, sdl2.KMOD_LCTRL | sdl2.KMOD_LSHIFT)
    assert app.presets_opened == 1
    assert effect.calls == []


def test_ctrl_p_still_steps_the_preset() -> None:
    effect = _PresetEffect()
    app = _App(effect=effect)
    _handler(app).handle(sdl2.SDLK_p, sdl2.KMOD_LCTRL)
    assert effect.calls == ['prev_preset']
    assert app.presets_opened == 0
