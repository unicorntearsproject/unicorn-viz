"""Regression tests for ``tools/validate_glsl.py`` (tools audit 2026-11-25).

B-P2-5: shaders held in a dict or tuple, wrapped in a call or passed by
position were invisible, and a Python syntax error exited 0.  B-P2-4:
drop-in shaders were never validated by any hook.  B-P3-1 (same function):
``INVERT_FRAG`` was compiled as a vertex shader because it contains "VERT".

Shader files are written to a scratch folder and the module's ``ROOT`` is
pointed there, so nothing in the repository is scanned or written.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

_REPO = Path(__file__).resolve().parents[1]

_FRAG_OK = '#version 330\nout vec4 fragColor;\nvoid main() { fragColor = vec4(1.0); }\n'
_FRAG_BAD = '#version 330\nout vec4 fragColor;\nvoid main() { fragColor = vec4(1.0) }\n'
_VERT_OK = '#version 330\nin vec2 in_vert;\nvoid main() { gl_Position = vec4(in_vert, 0.0, 1.0); }\n'

needs_glslang = pytest.mark.skipif(shutil.which('glslangValidator') is None,
                                   reason='glslangValidator not installed')


def _load(root: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        'w3_validate_glsl', _REPO / 'tools' / 'validate_glsl.py')
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)  # dataclasses look it up
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, 'ROOT', root)
    return mod


def _write(root: Path, name: str, body: str) -> Path:
    path = root / name
    path.write_text(body)
    return path


@needs_glslang
@pytest.mark.parametrize('body', [
    f'SHADERS = {{"frag": {_FRAG_BAD!r}}}\n',
    f'PAIR = ({_VERT_OK!r}, {_FRAG_BAD!r})\n',
    f'import textwrap\n_FRAG = textwrap.dedent({_FRAG_BAD!r})\n',
    f'def build(ctx):\n    return ctx.program({_VERT_OK!r}, {_FRAG_BAD!r})\n',
    f'def build():\n    return {_FRAG_BAD!r}\n',
])
def test_hidden_broken_shader_is_found_and_fails(
        body: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    mod = _load(tmp_path, monkeypatch)
    _write(tmp_path, 'fx.py', body)
    assert mod.main([str(tmp_path)]) == 1
    assert 'Validation failures: 1' in capsys.readouterr().out


@needs_glslang
def test_invert_frag_is_a_fragment_shader(tmp_path: Path,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load(tmp_path, monkeypatch)
    _write(tmp_path, 'fx.py', f'INVERT_FRAG = {_FRAG_OK!r}\n')
    assert mod.main([str(tmp_path)]) == 0
    shaders, _ = mod._extract_from_file(tmp_path / 'fx.py')
    assert [s.stage for s in shaders] == ['frag']


@needs_glslang
def test_python_syntax_error_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load(tmp_path, monkeypatch)
    _write(tmp_path, 'broken.py', 'def oops(:\n')
    assert mod.main([str(tmp_path)]) == 1


@needs_glslang
def test_missing_target_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load(tmp_path, monkeypatch)
    assert mod.main([str(tmp_path / 'nope')]) == 2


@needs_glslang
def test_fstring_shader_is_reported_and_strict_fails(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    mod = _load(tmp_path, monkeypatch)
    _write(tmp_path, 'fx.py', 'N = 3\n_FRAG = f"#version 330\\nconst int n = {N};\\n"\n')
    assert mod.main([str(tmp_path)]) == 0
    assert 'Runtime-built (f-string) shaders not validated: 1' in capsys.readouterr().out
    assert mod.main(['--strict', str(tmp_path)]) == 1


def test_push_hook_validates_dropin_shaders() -> None:
    cfg = yaml.safe_load((_REPO / '.pre-commit-config.yaml').read_text())
    hooks = {h['id']: h for r in cfg['repos'] for h in r['hooks']}
    hook = hooks['glsl-validate-all']
    assert 'validate_glsl.py' in hook['entry'] and 'drop-ins' in hook['entry']
    assert hook.get('always_run') is True
    assert hook.get('stages') == ['pre-push']
    assert '--strict' in hook['entry']  # B-P2-5: f-string/unknown-stage shaders fail
    commit_entry = hooks['glsl-validate']['entry']  # commit hook kept
    assert commit_entry.endswith('validate_glsl.py --strict')
