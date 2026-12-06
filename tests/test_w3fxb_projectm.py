"""projectm-01 regressions from the 2026-11-26 effects audit.

- P2-22: libprojectM's render ran with no GL state saved or restored, so the
  state it left (its FBO, viewport, enables, program, VAO, textures) leaked
  into the next pass.  libprojectM cannot initialise in a bare EGL context,
  so a fake library scribbles GL state through real GL entry points and the
  bridge's guard is checked against the driver.
- P2-24: a preset file name that is not valid UTF-8 raised at the native
  boundary.
- P2-21: bulk enable/disable snapshots were written inside the drop-in.

Offscreen only (EGL); the GL tests skip when no context is available.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
from pathlib import Path

import numpy as np
import pytest

from unicornviz.dropins import load_dropin_symbol


@pytest.fixture(scope='module')
def pm():
    try:
        cls = load_dropin_symbol('projectm-01/projectm_effect.py', 'ProjectMEffect')
    except Exception as exc:  # pragma: no cover - drop-in or sdl2 absent
        pytest.skip(f'projectm-01 unavailable: {exc}')
    return sys.modules[cls.__module__]


@pytest.fixture(scope='module')
def gl():
    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f'no headless EGL context: {exc}')
    egl = ctypes.CDLL(ctypes.util.find_library('EGL') or 'libEGL.so.1')
    egl.eglGetProcAddress.restype = ctypes.c_void_p
    egl.eglGetProcAddress.argtypes = [ctypes.c_char_p]

    def resolve(name: bytes) -> int:
        return egl.eglGetProcAddress(name) or 0

    yield ctx, resolve
    ctx.release()


class _Scribbler:
    """Raw GL calls standing in for what libprojectM does inside a call."""

    def __init__(self, resolve, ctx) -> None:
        def fn(name, *argtypes):
            return ctypes.CFUNCTYPE(None, *argtypes)(resolve(name))

        u, i = ctypes.c_uint, ctypes.c_int
        self.bind_fbo = fn(b'glBindFramebuffer', u, u)
        self.viewport = fn(b'glViewport', i, i, i, i)
        self.scissor = fn(b'glScissor', i, i, i, i)
        self.enable = fn(b'glEnable', u)
        self.disable = fn(b'glDisable', u)
        self.blend_func = fn(b'glBlendFuncSeparate', u, u, u, u)
        self.blend_eq = fn(b'glBlendEquationSeparate', u, u)
        self.use_program = fn(b'glUseProgram', u)
        self.bind_vao = fn(b'glBindVertexArray', u)
        self.active_texture = fn(b'glActiveTexture', u)
        self.bind_texture = fn(b'glBindTexture', u, u)
        self.bind_sampler = fn(b'glBindSampler', u, u)
        # projectM's own objects.
        self.own_fbo = ctx.framebuffer([ctx.texture((8, 8), 4)])
        self.own_prog = ctx.program(
            vertex_shader='#version 330\nin vec2 p;\nvoid main(){gl_Position=vec4(p,0,1);}',
            fragment_shader='#version 330\nout vec4 c;\nvoid main(){c=vec4(1);}')
        self.own_vao = ctx.vertex_array(self.own_prog, [])
        self.own_tex = ctx.texture((4, 4), 4)
        gen_samplers = ctypes.CFUNCTYPE(None, i, ctypes.POINTER(u))(resolve(b'glGenSamplers'))
        sampler = u(0)
        gen_samplers(1, ctypes.byref(sampler))
        self.own_sampler = sampler.value
        self.calls: list[tuple] = []

    def scribble(self) -> None:
        self.bind_fbo(0x8D40, self.own_fbo.glo)      # GL_FRAMEBUFFER
        self.viewport(1, 2, 7, 7)
        self.scissor(3, 3, 2, 2)
        self.enable(0x0B71)                           # DEPTH_TEST
        self.enable(0x0C11)                           # SCISSOR_TEST
        self.disable(0x0BE2)                          # BLEND
        self.blend_func(1, 1, 1, 1)                   # ONE, ONE
        self.blend_eq(0x800B, 0x800B)                 # FUNC_REVERSE_SUBTRACT
        self.use_program(self.own_prog.glo)
        self.bind_vao(self.own_vao.glo)
        for unit in (0, 3):
            self.active_texture(0x84C0 + unit)
            self.bind_texture(0x0DE1, self.own_tex.glo)
            self.bind_sampler(unit, self.own_sampler)
        self.active_texture(0x84C0 + 5)

    # The libprojectM entry points the bridge calls.
    def projectm_opengl_render_frame_fbo(self, handle, fbo) -> None:
        self.calls.append(('render_fbo', int(fbo.value)))
        self.scribble()

    def projectm_opengl_render_frame(self, handle) -> None:
        self.calls.append(('render',))
        self.scribble()

    def projectm_load_preset_file(self, handle, path, smooth) -> None:
        self.calls.append(('load', path, smooth))
        self.scribble()

    def projectm_set_window_size(self, handle, w, h) -> None:
        self.calls.append(('size', w, h))
        self.scribble()


def _bridge(pm, gl, lib):
    ctx, resolve = gl
    bridge = pm._ProjectMBridge.__new__(pm._ProjectMBridge)
    bridge._lib = lib
    bridge._handle = 1
    bridge.gl_state = pm._GLStateGuard(resolve)
    get = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.POINTER(ctypes.c_int))(
        resolve(b'glGetIntegerv'))
    bridge._gl_get_integerv = get
    bridge._configured = None
    return bridge


def _app_state(ctx):
    """What the app has set through moderngl before projectM runs."""
    import moderngl
    target = ctx.framebuffer([ctx.texture((32, 16), 4)])
    target.use()
    ctx.viewport = (0, 0, 32, 16)
    ctx.enable(moderngl.BLEND)
    ctx.disable(moderngl.DEPTH_TEST)
    ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
    tex = ctx.texture((2, 2), 4)
    tex.use(location=0)
    return target, tex


@pytest.mark.parametrize('call', ['render', 'load', 'size'])
def test_native_calls_leave_gl_state_as_they_found_it(pm, gl, call):
    ctx, resolve = gl
    lib = _Scribbler(resolve, ctx)
    bridge = _bridge(pm, gl, lib)
    target, tex = _app_state(ctx)
    before = bridge.gl_state.save()
    if call == 'render':
        bridge.render()
        assert lib.calls == [('render_fbo', target.glo)]
    elif call == 'load':
        bridge.load_preset('/presets/a.milk', True)
    else:
        bridge.set_window_size(640, 360)
    assert len(lib.calls) == 1
    assert bridge.gl_state.save() == before
    assert ctx.error == 'GL_NO_ERROR'


def test_next_moderngl_pass_draws_where_the_app_left_off(pm, gl):
    """After projectM renders, a moderngl draw with no re-bind lands in the
    app's target at the app's viewport, not in projectM's FBO."""
    import moderngl
    ctx, resolve = gl
    lib = _Scribbler(resolve, ctx)
    bridge = _bridge(pm, gl, lib)
    target, _tex = _app_state(ctx)
    ctx.disable(moderngl.BLEND)
    target.clear(0.0, 0.0, 0.0, 1.0)
    prog = ctx.program(
        vertex_shader='#version 330\nin vec2 p;\nvoid main(){gl_Position=vec4(p,0,1);}',
        fragment_shader='#version 330\nout vec4 c;\nvoid main(){c=vec4(0,1,0,1);}')
    vbo = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype='f4').tobytes())
    vao = ctx.vertex_array(prog, [(vbo, '2f', 'p')])
    bridge.render()
    vao.render(moderngl.TRIANGLE_STRIP)
    px = np.frombuffer(target.read(components=3), dtype=np.uint8).reshape(16, 32, 3)
    assert (px[..., 1] == 255).all(), 'the next pass missed the app target'
    for obj in (vao, vbo, prog):
        obj.release()


def test_preset_file_name_that_is_not_utf8_reaches_the_library(pm, gl):
    ctx, resolve = gl
    lib = _Scribbler(resolve, ctx)
    bridge = _bridge(pm, gl, lib)
    raw = b'/presets/caf\xe9 \xff.milk'           # Latin-1 bytes, invalid UTF-8
    bridge.load_preset(os.fsdecode(raw), False)
    assert lib.calls == [('load', raw, False)]


def test_bulk_snapshots_are_written_under_runtime_not_the_dropin(pm, tmp_path, monkeypatch):
    dropin_states = Path(pm.__file__).parent / 'states'
    existed = dropin_states.exists()
    monkeypatch.setattr(pm.ProjectMEffect, '_runtime_preset_state_file',
                        lambda self: tmp_path / 'runtime' / 'projectm' / 'preset_manager_state.json')
    effect = pm.ProjectMEffect.__new__(pm.ProjectMEffect)
    effect._disabled_presets = {'a.milk'}
    effect._deleted_presets = set()
    assert effect._preset_states_dir() == tmp_path / 'runtime' / 'projectm' / 'states'
    effect._snapshot_bulk_state('disable-all')
    assert len(list((tmp_path / 'runtime' / 'projectm' / 'states').glob('state-*.json'))) == 1
    assert dropin_states.exists() == existed


def test_default_snapshot_dir_is_the_apps_runtime_dir(pm):
    from unicornviz.paths import APP_ROOT
    effect = pm.ProjectMEffect.__new__(pm.ProjectMEffect)
    assert effect._preset_states_dir() == APP_ROOT / 'runtime' / 'projectm' / 'states'
    ignore = (Path(pm.__file__).parent / '.gitignore').read_text(encoding='utf-8').split()
    assert 'states/' in ignore
