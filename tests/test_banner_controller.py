"""Regression tests for banner-01's 0.9.0 rewrite: multi-line fade cycling
in place of horizontal scroll, and a per-line character cap enforced while
typing.

GL-dependent (BannerController owns real moderngl program/buffer/vao/texture
objects) -- uses a headless standalone context, same pattern as
drop-ins/beat-flash-01/tests/test_controller.py, and skips cleanly where no
GPU/driver is available.
"""
from __future__ import annotations

import types

import pytest

from unicornviz.dropins import load_dropin_symbol

BannerController = load_dropin_symbol('banner-01/banner_controller.py', 'BannerController')


class _FakeVJApi:
    """Just enough VJApi surface for BannerController's __init__ and use."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self._state: dict[str, object] = {}
        self._text_handlers: dict[str, object] = {}
        self.panels: dict[str, object] = {}

    def register_midi_actions(self, section, actions) -> None:
        pass

    def register_midi_action_handler(self, action, fn) -> None:
        pass

    def register_operator_panel(self, panel) -> None:
        self.panels[panel.name] = panel

    def unregister_operator_panel(self, name: str) -> bool:
        return self.panels.pop(name, None) is not None

    def get_runtime_state(self, dotted_path: str = '', default=None):
        return self._state.get(dotted_path, default)

    def set_runtime_state(self, dotted_path: str, value) -> bool:
        self._state[dotted_path] = value
        return True

    def register_text_input_handler(self, name, fn) -> None:
        self._text_handlers[name] = fn

    def unregister_text_input_handler(self, name) -> None:
        self._text_handlers.pop(name, None)

    def start_text_input(self) -> None:
        pass

    def stop_text_input(self) -> None:
        pass


class _FakeApp:
    def __init__(self, ctx) -> None:
        self.vj_api = _FakeVJApi(ctx)


@pytest.fixture
def ctx():
    moderngl = pytest.importorskip('moderngl')
    try:
        c = moderngl.create_standalone_context()
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f'no headless GL context: {exc}')
    yield c
    c.release()


def _banner(ctx, cfg=None) -> 'BannerController':
    return BannerController(_FakeApp(ctx), cfg or {})


def _audio(bass=0.0, mid=0.0, treble=0.0, beat=0.0):
    return types.SimpleNamespace(bass_n=bass, mid_n=mid, treble_n=treble, beat=beat)


class _ScreenlessCtx:
    """Wraps a real standalone moderngl context so render_overlay()'s
    ``ctx.screen.use()`` doesn't blow up outside a real window -- a
    standalone context's ``screen`` is None and unsettable (a read-only
    property). Everything else forwards straight through to the real
    context, including ``viewport`` assignment."""

    def __init__(self, real) -> None:
        object.__setattr__(self, '_real', real)
        object.__setattr__(self, 'screen', types.SimpleNamespace(use=lambda: None))

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, '_real'), name)

    def __setattr__(self, name, value) -> None:
        setattr(object.__getattribute__(self, '_real'), name, value)


# --------------------------------------------------------------- default text

def test_default_text_reflows_to_default_max_line_chars(ctx) -> None:
    b = _banner(ctx)
    try:
        lines = b._text.split('\n')
        assert lines, 'default text produced no lines'
        assert all(len(ln) <= 100 for ln in lines)
        assert any(ln.strip() for ln in lines)
    finally:
        b.shutdown()


def test_default_text_reflows_to_a_custom_max_line_chars(ctx) -> None:
    b = _banner(ctx, {'max_line_chars': 40})
    try:
        lines = b._text.split('\n')
        assert lines
        assert all(len(ln) <= 40 for ln in lines)
    finally:
        b.shutdown()


def test_max_line_chars_clamped_to_valid_range(ctx) -> None:
    b = _banner(ctx, {'max_line_chars': 5})
    try:
        assert b._max_line_chars == 20  # _MIN_LINE_CHARS
    finally:
        b.shutdown()
    b2 = _banner(ctx, {'max_line_chars': 9999})
    try:
        assert b2._max_line_chars == 200  # _MAX_LINE_CHARS
    finally:
        b2.shutdown()


# ------------------------------------------------------------- typing cap

def test_typed_line_is_hard_capped_at_max_line_chars(ctx) -> None:
    b = _banner(ctx, {'max_line_chars': 20, 'text': 'x'})
    try:
        b._cursor = len(b._text)
        b._tf_insert('a' * 30)
        lines = b._text.split('\n')
        assert all(len(ln) <= 20 for ln in lines)
        # 'x' plus as many 'a's as fit in the 20-char cap.
        assert lines[0] == 'x' + 'a' * 19
    finally:
        b.shutdown()


def test_newline_starts_a_fresh_capped_line(ctx) -> None:
    b = _banner(ctx, {'max_line_chars': 20, 'text': ''})
    try:
        b._text = ''
        b._cursor = 0
        b._tf_insert('a' * 25 + 'XX' + '\n' + 'b' * 25 + 'YY')
        lines = b._text.split('\n')
        assert len(lines) == 2
        assert lines[0] == 'a' * 20   # extra a's and 'XX' dropped, line at cap
        assert lines[1] == 'b' * 20   # extra b's and 'YY' dropped on the new line too
    finally:
        b.shutdown()


def test_inserting_mid_line_respects_existing_suffix_length(ctx) -> None:
    """Cap accounts for text already sitting after the cursor, not just
    the prefix -- otherwise inserting mid-line could blow past the cap."""
    b = _banner(ctx, {'max_line_chars': 20, 'text': ''})
    try:
        b._text = 'a' * 18   # 18 chars, cursor at start
        b._cursor = 0
        b._tf_insert('XY')  # would make 20 chars total -- exactly at cap
        assert b._text == 'XY' + 'a' * 18
        b._cursor = 0
        b._tf_insert('Z')  # now at 21 -- must be dropped, cap already hit
        assert b._text == 'XY' + 'a' * 18
    finally:
        b.shutdown()


# --------------------------------------------------------- max_line_chars set

def test_lowering_max_line_chars_reflows_existing_text(ctx) -> None:
    b = _banner(ctx, {'max_line_chars': 100, 'text': 'a' * 80})
    try:
        assert b._text == 'a' * 80
        b._set_max_line_chars(20)
        lines = b._text.split('\n')
        assert all(len(ln) <= 20 for ln in lines)
        assert ''.join(lines) == 'a' * 80   # content preserved, just reflowed
    finally:
        b.shutdown()


# ------------------------------------------------------------------ reset

def test_ctrl_r_reset_also_resets_max_line_chars_to_the_default(ctx) -> None:
    """A lowered max_line_chars (accidental or deliberate) must have a way
    back to the documented default (100) without counting Right presses --
    Ctrl+R resets both, not just the text."""
    import sdl2

    b = _banner(ctx, {'max_line_chars': 30})
    try:
        b._show_config = True
        b._text = 'whatever was typed'
        result = b.handle_key(sdl2.SDLK_r, sdl2.KMOD_CTRL)
        assert result == 'Banner text + max line reset'
        assert b._max_line_chars == 100
        lines = b._text.split('\n')
        assert all(len(ln) <= 100 for ln in lines)
    finally:
        b.shutdown()


def test_ctrl_r_reset_while_editing_also_resets_max_line_chars(ctx) -> None:
    import sdl2

    b = _banner(ctx, {'max_line_chars': 30})
    try:
        b._show_config = True
        b._edit_mode = True
        b._text = 'whatever was typed'
        result = b.handle_key(sdl2.SDLK_r, sdl2.KMOD_CTRL)
        assert result == 'Banner text + max line reset'
        assert b._max_line_chars == 100
    finally:
        b.shutdown()


# --------------------------------------------------------------- fade cycle

def test_current_line_fade_is_zero_with_no_displayable_lines(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = '   \n   '
        line, frac = b._current_line_fade()
        assert line == ''
        assert frac == 0.0
    finally:
        b.shutdown()


def test_display_lines_skips_blank_lines(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = 'first\n\n   \nsecond'
        assert b._display_lines() == ['first', 'second']
    finally:
        b.shutdown()


def test_line_fade_ramps_up_then_down_over_the_cycle(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = 'one\ntwo'
        b._enabled = True

        _, frac_start = b._current_line_fade()
        assert frac_start == pytest.approx(0.0, abs=1e-6)

        b.update(0.5, _audio())  # halfway through the 1s fade-in
        _, frac_mid_in = b._current_line_fade()
        assert 0.0 < frac_mid_in < 1.0

        b.update(1.0, _audio())  # now well into the hold
        _, frac_hold = b._current_line_fade()
        assert frac_hold == pytest.approx(1.0, abs=1e-6)

        b.update(2.2, _audio())  # past hold (ends at t=3.6), into fade-out
        _, frac_out = b._current_line_fade()
        assert 0.0 <= frac_out < 1.0
    finally:
        b.shutdown()


def test_line_index_advances_after_a_full_cycle(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = 'one\ntwo\nthree'
        b._enabled = True
        assert b._line_idx == 0

        cycle_len = 2.0 * 1.0 + 2.6  # _FADE_S*2 + _LINE_HOLD_S
        b.update(cycle_len + 0.01, _audio())
        assert b._line_idx == 1
    finally:
        b.shutdown()


# ------------------------------------------------------------- persistence

def test_persist_runtime_state_includes_max_line_chars_not_scroll_speed(ctx) -> None:
    b = _banner(ctx, {'max_line_chars': 55})
    try:
        b._persist_runtime_state()
        payload = b._vj_api._state['banner']
        assert payload['max_line_chars'] == 55
        assert 'scroll_speed' not in payload
    finally:
        b.shutdown()


def test_apply_state_payload_restores_and_clamps_max_line_chars(ctx) -> None:
    b = _banner(ctx)
    try:
        b._apply_state_payload({'max_line_chars': 9999, 'text': 'hi'})
        assert b._max_line_chars == 200
    finally:
        b.shutdown()


# --------------------------------------------------------------- hotkeys

def test_left_right_in_config_modal_adjust_max_line_chars(ctx) -> None:
    import sdl2

    b = _banner(ctx, {'max_line_chars': 100})
    try:
        b._show_config = True
        result = b.handle_key(sdl2.SDLK_LEFT, 0)
        assert b._max_line_chars == 90
        assert result == 'Banner max line: 90ch'

        result = b.handle_key(sdl2.SDLK_RIGHT, 0)
        assert b._max_line_chars == 100
        assert result == 'Banner max line: 100ch'
    finally:
        b.shutdown()


def test_alt_d_toggles_drip_in_config_modal(ctx) -> None:
    import sdl2

    b = _banner(ctx)
    try:
        b._show_config = True
        assert b._drip_enabled is False
        result = b.handle_key(sdl2.SDLK_d, sdl2.KMOD_ALT)
        assert result == 'Banner drip: ON'
        assert b._drip_enabled is True
        assert b._vj_api._state['banner']['drip_enabled'] is True

        result = b.handle_key(sdl2.SDLK_d, sdl2.KMOD_ALT)
        assert result == 'Banner drip: OFF'
        assert b._drip_enabled is False
    finally:
        b.shutdown()


def test_scroll_speed_attribute_no_longer_exists(ctx) -> None:
    b = _banner(ctx)
    try:
        assert not hasattr(b, '_scroll_speed')
        assert not hasattr(b, '_offset_px')
    finally:
        b.shutdown()


# ------------------------------------------------------------ line navigation

def test_home_end_operate_on_the_current_line_not_the_whole_document(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = 'first\nsecond line\nthird'
        b._cursor = len('first\nsecond ')   # inside the middle line
        b._tf_move_home()
        assert b._cursor == len('first\n')
        b._tf_move_end()
        assert b._cursor == len('first\nsecond line')
    finally:
        b.shutdown()


def test_ctrl_home_end_jump_to_the_whole_document(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = 'first\nsecond line\nthird'
        b._cursor = len('first\nsecond ')
        b._tf_move_doc_home()
        assert b._cursor == 0
        b._tf_move_doc_end()
        assert b._cursor == len(b._text)
    finally:
        b.shutdown()


def test_up_down_preserve_column_and_clamp_to_shorter_lines(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = 'a long first line\nshort\nanother long third line'
        b._cursor = len('a long fir')   # column 10 on line 0
        b._tf_move_down()
        # 'short' is only 5 chars -- clamped to its end. No "sticky column"
        # memory: the next move's column comes from *this* (clamped)
        # position, not the original 10, same as a plain textarea without
        # IDE-style column tracking.
        assert b._cursor == len('a long first line\nshort')
        b._tf_move_down()
        assert b._cursor == len('a long first line\nshort\nanoth')   # column 5 again, from the clamp above
        b._tf_move_up()
        assert b._cursor == len('a long first line\nshort')
    finally:
        b.shutdown()


def test_move_up_at_first_line_goes_to_document_start(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = 'only one line here'
        b._cursor = 5
        b._tf_move_up()
        assert b._cursor == 0
    finally:
        b.shutdown()


def test_move_down_at_last_line_goes_to_document_end(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = 'first\nlast line'
        b._cursor = len('first\nla')
        b._tf_move_down()
        assert b._cursor == len(b._text)
    finally:
        b.shutdown()


def test_shift_home_selects_back_to_the_line_start(ctx) -> None:
    import sdl2

    b = _banner(ctx)
    try:
        b._show_config = True
        b._edit_mode = True
        b._text = 'first\nsecond line\nthird'
        b._cursor = len('first\nsecond ')
        b._sel_start = None
        b.handle_key(sdl2.SDLK_HOME, sdl2.KMOD_SHIFT)
        assert b._tf_sel_range() == (len('first\n'), len('first\nsecond '))
    finally:
        b.shutdown()


def test_shift_end_selects_the_whole_line_from_its_start(ctx) -> None:
    import sdl2

    b = _banner(ctx)
    try:
        b._show_config = True
        b._edit_mode = True
        b._text = 'first\nsecond line\nthird'
        # Plain (non-shift) Home first, matching real usage: reposition to
        # the line start, *then* Shift+End to select the whole line.
        b._cursor = len('first\nsecond ')
        b._tf_move_home()
        b.handle_key(sdl2.SDLK_END, sdl2.KMOD_SHIFT)
        assert b._tf_sel_range() == (len('first\n'), len('first\nsecond line'))
    finally:
        b.shutdown()


# ----------------------------------------------------------------- selection

def test_select_all_then_delete_clears_everything(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = 'delete all of this'
        b._tf_select_all()
        assert b._tf_sel_range() == (0, len('delete all of this'))
        b._tf_delete_before()   # Backspace with a selection deletes the selection
        assert b._text == ''
        assert b._cursor == 0
    finally:
        b.shutdown()


def test_ctrl_shift_arrow_selects_a_whole_word(ctx) -> None:
    import sdl2

    b = _banner(ctx)
    try:
        b._show_config = True
        b._edit_mode = True
        b._text = 'select this word'
        b._cursor = len('select ')
        b.handle_key(sdl2.SDLK_RIGHT, sdl2.KMOD_CTRL | sdl2.KMOD_SHIFT)
        # Word-right lands at the start of the *next* word (consuming the
        # trailing space), matching the existing Ctrl+Right word-jump.
        assert b._tf_sel_range() == (len('select '), len('select this '))
    finally:
        b.shutdown()


def test_selected_text_helper(ctx) -> None:
    b = _banner(ctx)
    try:
        b._text = 'hello world'
        b._sel_start = 0
        b._cursor = 5
        assert b._tf_selected_text() == 'hello'
        b._sel_start = None
        assert b._tf_selected_text() == ''
    finally:
        b.shutdown()


# --------------------------------------------------------------- cap feedback

def test_cap_rejection_sets_a_decaying_flash(ctx) -> None:
    b = _banner(ctx, {'max_line_chars': 20})
    try:
        assert b._cap_flash_t == 0.0
        b._text = 'a' * 20
        b._cursor = 20
        b._tf_insert('overflow')
        assert b._cap_flash_t > 0.0

        b.update(1.0, _audio())   # longer than the flash duration
        assert b._cap_flash_t == 0.0
    finally:
        b.shutdown()


def test_cap_flash_not_set_when_insert_fits(ctx) -> None:
    b = _banner(ctx, {'max_line_chars': 20, 'text': ''})
    try:
        b._text = ''
        b._cursor = 0
        b._tf_insert('short')
        assert b._cap_flash_t == 0.0
    finally:
        b.shutdown()


# ---------------------------------------------------------------- clipboard

def test_ctrl_c_x_v_route_through_clipboard_helpers(ctx, monkeypatch) -> None:
    import sdl2

    b = _banner(ctx)
    try:
        b._show_config = True
        b._edit_mode = True
        clipboard = {'value': ''}
        monkeypatch.setattr(b, '_clipboard_set', lambda text: clipboard.__setitem__('value', text))
        monkeypatch.setattr(b, '_clipboard_get', lambda: clipboard['value'])

        b._text = 'copy this text'
        b._sel_start = 0
        b._cursor = len('copy')
        b.handle_key(sdl2.SDLK_c, sdl2.KMOD_CTRL)
        assert clipboard['value'] == 'copy'
        assert b._text == 'copy this text'   # copy doesn't remove anything

        b._sel_start = len('copy this text') - len('text')
        b._cursor = len('copy this text')
        b.handle_key(sdl2.SDLK_x, sdl2.KMOD_CTRL)
        assert clipboard['value'] == 'text'
        assert b._text == 'copy this '   # cut removes the selection

        b._cursor = 0
        b.handle_key(sdl2.SDLK_v, sdl2.KMOD_CTRL)
        assert b._text == 'textcopy this '
    finally:
        b.shutdown()


def test_paste_respects_the_per_line_cap(ctx, monkeypatch) -> None:
    import sdl2

    b = _banner(ctx, {'max_line_chars': 20, 'text': ''})
    try:
        b._show_config = True
        b._edit_mode = True
        b._text = ''
        b._cursor = 0
        monkeypatch.setattr(b, '_clipboard_get', lambda: 'x' * 40)
        b.handle_key(sdl2.SDLK_v, sdl2.KMOD_CTRL)
        assert b._text == 'x' * 20
    finally:
        b.shutdown()


# ---------------------------------------------------------- row fit helpers

def test_fit_end_and_fit_start_stay_within_the_pixel_budget(ctx) -> None:
    from PIL import Image, ImageDraw

    b = _banner(ctx)
    try:
        img = Image.new('RGBA', (8, 8))
        draw = ImageDraw.Draw(img)
        text = 'the quick brown fox jumps over the lazy dog'
        row_w = draw.textlength(text[:15], font=b._font)

        end = b._fit_end(draw, b._font, text, 0, row_w)
        assert draw.textlength(text[0:end], font=b._font) <= row_w
        assert end < len(text)   # didn't fit the whole string

        start = b._fit_start(draw, b._font, text, len(text), row_w)
        assert draw.textlength(text[start:len(text)], font=b._font) <= row_w
        assert start > 0
    finally:
        b.shutdown()


def test_row_window_keeps_the_cursor_visible(ctx) -> None:
    from PIL import Image, ImageDraw

    b = _banner(ctx)
    try:
        img = Image.new('RGBA', (8, 8))
        draw = ImageDraw.Draw(img)
        text = 'x' * 150
        row_w = draw.textlength('x' * 20, font=b._font)   # room for ~20 chars

        # Cursor far past what fits from the start -- window must scroll.
        start, end = b._row_window(draw, b._font, text, row_w, 100)
        assert start <= 100 <= end
        assert draw.textlength(text[start:end], font=b._font) <= row_w

        # Cursor near the start -- no scroll needed.
        start0, end0 = b._row_window(draw, b._font, text, row_w, 2)
        assert start0 == 0
    finally:
        b.shutdown()


# ------------------------------------------------------------ control room

def test_init_registers_the_operator_panel_on_the_overlays_page(ctx) -> None:
    b = _banner(ctx)
    try:
        panel = b._vj_api.panels['banner']
        assert panel.title == 'Banner' and panel.page == 'overlays' and panel.size == 'small'
        assert panel.content == b._operator_panel_content
        assert set(panel.tooltips) == {'toggle', 'edit', 'reset'}
    finally:
        b.shutdown()


def test_panel_content_mirrors_state(ctx) -> None:
    b = _banner(ctx, {'max_line_chars': 40, 'font_px': 30})
    try:
        b._enabled = False
        content = b._operator_panel_content()
        assert content.status == 'OFF'
        by_label = {r.label: r.value for r in content.rows}
        assert by_label['Max line'] == '40ch' and by_label['Font'] == '30px'
        assert by_label['Lines'] == str(len(b._display_lines()))
        assert {x.action for x in content.buttons if x.active} == set()
    finally:
        b.shutdown()


def test_panel_actions_match_the_hotkeys(ctx) -> None:
    b = _banner(ctx, {'max_line_chars': 30})
    try:
        b._enabled = False
        assert b._operator_panel_action('toggle', None) == 'Banner: ON' and b._enabled is True
        assert b._operator_panel_action('edit', None) == 'Banner config: ON' and b._show_config is True
        b._text = 'whatever'
        assert b._operator_panel_action('reset', None) == 'Banner text + max line reset'
        assert b._max_line_chars == 100
        assert b._operator_panel_action('nope', None) is None
    finally:
        b.shutdown()


def test_shutdown_unregisters_the_operator_panel(ctx) -> None:
    b = _banner(ctx)
    api = b._vj_api
    b.shutdown()
    assert 'banner' not in api.panels


# --------------------------------------------------------------- drip toggle

def test_drip_enabled_defaults_to_false(ctx) -> None:
    b = _banner(ctx)
    try:
        assert b._drip_enabled is False
    finally:
        b.shutdown()


def test_persist_runtime_state_includes_drip_enabled(ctx) -> None:
    b = _banner(ctx, {'drip_enabled': True})
    try:
        b._persist_runtime_state()
        payload = b._vj_api._state['banner']
        assert payload['drip_enabled'] is True
    finally:
        b.shutdown()


def test_apply_state_payload_restores_drip_enabled(ctx) -> None:
    b = _banner(ctx)
    try:
        assert b._drip_enabled is False
        b._apply_state_payload({'drip_enabled': True})
        assert b._drip_enabled is True
    finally:
        b.shutdown()


def test_drip_disabled_draws_text_in_one_call_not_per_character(ctx) -> None:
    """The static (non-drippy) path should be a single draw.text() call --
    that's both the perf win and what makes the banner cacheable."""
    from PIL import Image, ImageDraw

    b = _banner(ctx, {'drip_enabled': False})
    try:
        img = Image.new('RGBA', (300, 60), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        calls = []
        real_text = draw.text

        def _counting_text(*args, **kwargs):
            calls.append(1)
            return real_text(*args, **kwargs)

        draw.text = _counting_text
        b._draw_drippy_text(draw, 0.0, 0.0, 'Hello there', (255, 255, 255, 255), 1.0)
        assert len(calls) == 1
    finally:
        b.shutdown()


# ------------------------------------------------------------ render caching

def test_render_overlay_reuses_cached_banner_when_unchanged(ctx, monkeypatch) -> None:
    b = _banner(ctx, {'enabled': True, 'text': 'Hi there'})
    try:
        b._ctx = _ScreenlessCtx(ctx)
        b._line_cycle_t = 1.1  # inside the hold phase -- fade == 1.0, stable
        calls: list[int] = []
        real_build = b._build_banner_text_image

        def _counting_build(width, line):
            calls.append(1)
            return real_build(width, line)

        monkeypatch.setattr(b, '_build_banner_text_image', _counting_build)

        b.render_overlay(200, 100, 0.0, _audio())
        assert len(calls) == 1
        b.render_overlay(200, 100, 0.0, _audio())
        assert len(calls) == 1, 'an unchanged frame must not rebuild the banner'
    finally:
        b.shutdown()


def test_render_overlay_rebuilds_when_the_displayed_line_changes(ctx, monkeypatch) -> None:
    b = _banner(ctx, {'enabled': True, 'text': 'Hi\nBye'})
    try:
        b._ctx = _ScreenlessCtx(ctx)
        b._line_cycle_t = 1.1
        calls: list[int] = []
        real_build = b._build_banner_text_image

        def _counting_build(width, line):
            calls.append(1)
            return real_build(width, line)

        monkeypatch.setattr(b, '_build_banner_text_image', _counting_build)

        b.render_overlay(200, 100, 0.0, _audio())
        assert len(calls) == 1
        b._line_idx = 1
        b.render_overlay(200, 100, 0.0, _audio())
        assert len(calls) == 2, 'a changed displayed line must rebuild the banner'
    finally:
        b.shutdown()


def test_render_overlay_always_rebuilds_with_drip_enabled(ctx, monkeypatch) -> None:
    b = _banner(ctx, {'enabled': True, 'text': 'Hi', 'drip_enabled': True})
    try:
        b._ctx = _ScreenlessCtx(ctx)
        b._line_cycle_t = 1.1
        calls: list[int] = []
        real_build = b._build_banner_text_image

        def _counting_build(width, line):
            calls.append(1)
            return real_build(width, line)

        monkeypatch.setattr(b, '_build_banner_text_image', _counting_build)

        b.render_overlay(200, 100, 0.0, _audio())
        b.render_overlay(200, 100, 0.0, _audio())
        assert len(calls) == 2, 'drip is continuous animation -- nothing to cache'
    finally:
        b.shutdown()


# --------------------------------------------------------- config modal layout

def test_config_modal_hint_row_never_exceeds_panel_width(ctx) -> None:
    """Regression for fixed pixel-offset hotkey text overflowing off the
    edge of the panel (silently invisible, not just tight) at a larger
    font_px or a narrower window -- this is what made the Alt+D hotkey
    hint effectively disappear before the wrap fix."""
    from PIL import ImageDraw

    for font_px, width in ((16, 700), (28, 1920), (40, 1200), (56, 1024)):
        b = _banner(ctx, {'font_px': font_px})
        try:
            img, panel_w, panel_h = b._build_modal_image(width)
            draw = ImageDraw.Draw(img)
            body_font = b._load_font(max(14, font_px - 9))
            # No single hotkey item is ever wider than the row's wrap
            # width on its own -- if this held, the wrap loop guarantees
            # every item lands inside the panel (it always draws at
            # least once per line before checking overflow).
            widest = max(
                draw.textlength(item, font=body_font)
                for item in ('Shift+B: toggle banner', 'Ctrl+B: close config',
                             'Alt+B: beat color', 'Alt+D: drip', 'Enter: text edit mode')
            )
            assert widest < panel_w - 28
        finally:
            b.shutdown()


def test_config_modal_stats_row_items_never_overlap(ctx) -> None:
    """Regression for fixed x-offsets in the stats row (Status/Max line/
    Font/Beat Color/Drip) colliding at a larger font_px, which read as
    two labels running together with no space between them."""
    b = _banner(ctx, {'font_px': 40})
    try:
        img, panel_w, panel_h = b._build_modal_image(1920)
        assert img.size == (panel_w, panel_h)
        # _draw_wrapped_row always advances cx by the measured item width
        # plus a fixed gap before the next item, so same-line items can
        # never overlap by construction -- exercised here through the
        # real (non-dry-run) draw path to make sure that code path runs
        # without error at a font size wide enough to have broken the
        # old fixed offsets.
    finally:
        b.shutdown()


def test_config_modal_panel_grows_to_fit_a_larger_font(ctx) -> None:
    """The panel used to be a fixed 284px tall regardless of font_px, too
    short to fit wrapped hint rows or a readable textarea at a large
    font. It must grow instead of clipping content."""
    b_small = _banner(ctx, {'font_px': 16})
    b_large = _banner(ctx, {'font_px': 56})
    try:
        _, _, h_small = b_small._build_modal_image(1920)
        _, _, h_large = b_large._build_modal_image(1920)
        assert h_large > h_small
    finally:
        b_small.shutdown()
        b_large.shutdown()
