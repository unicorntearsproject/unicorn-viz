#!/usr/bin/env python3
"""Validate embedded GLSL shader strings with glslangValidator.

The script extracts every Python string literal that contains a GLSL
`#version` directive -- assigned to a name, passed by keyword or by
position, held in a dict, list or tuple, or wrapped in a call -- infers its
shader stage, writes it to a temporary `.vert` / `.frag` / related file, and
runs glslangValidator.

Stage inference: the name it is bound to, split into words (`INVERT_FRAG` is
a fragment shader, not a vertex one); a moderngl keyword
(`fragment_shader=`) or position in `program(vertex, fragment, ...)`; and
last, the source itself (`gl_Position` -> vertex, a `fragColor` / `gl_FragColor`
output -> fragment).

Exit codes: 0 all validated shaders passed; 1 a shader failed to compile or
a scanned file is not valid Python; 2 the validator binary is missing or a
named target does not exist.  With `--strict`, shaders whose stage cannot be
inferred and shaders built at runtime (f-strings, which cannot be checked
statically) also fail.
"""
from __future__ import annotations

import argparse
import ast
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGETS = ('unicornviz', 'drop-ins')
STAGE_SUFFIXES = {
    'VERT': 'vert',
    'VERTEX': 'vert',
    'FRAG': 'frag',
    'FRAGMENT': 'frag',
    'GEOM': 'geom',
    'GEOMETRY': 'geom',
    'COMP': 'comp',
    'COMPUTE': 'comp',
    'TESC': 'tesc',
    'TESSELLATION_CONTROL': 'tesc',
    'TESE': 'tese',
    'TESSELLATION_EVALUATION': 'tese',
}
KEYWORD_STAGES = {
    'vertex_shader': 'vert',
    'fragment_shader': 'frag',
    'geometry_shader': 'geom',
    'compute_shader': 'comp',
    'tess_control_shader': 'tesc',
    'tess_evaluation_shader': 'tese',
}


@dataclass(frozen=True)
class Shader:
    """Embedded shader source discovered in a Python file."""

    path: Path
    line: int
    name: str
    stage: str | None
    source: str


# moderngl's Context.program(vertex_shader, fragment_shader, geometry_shader,
# tess_control_shader, tess_evaluation_shader) positional order.
PROGRAM_POSITIONS = ('vert', 'frag', 'geom', 'tesc', 'tese')


def _stage_from_name(name: str) -> str | None:
    words = [w for w in re.split(r'[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])', name) if w]
    upper = {w.upper() for w in words}
    for token, suffix in STAGE_SUFFIXES.items():
        if token in upper:
            return suffix
    lowered = name.lower()
    if lowered in KEYWORD_STAGES:
        return KEYWORD_STAGES[lowered]
    for token in ('vert', 'frag', 'geom', 'comp'):
        if token in {w.lower() for w in words}:
            return token
    return None


def _stage_from_source(source: str) -> str | None:
    """Fallback: guess the stage from what the shader writes."""
    if 'gl_Position' in source:
        return 'vert'
    if 'gl_FragColor' in source or re.search(r'\bout\s+vec4\s+\w+\s*;', source) \
            or 'gl_FragCoord' in source:
        return 'frag'
    if 'local_size_x' in source:
        return 'comp'
    return None


def _target_name(target: ast.expr) -> str | None:
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


def _extract_from_file(
        path: Path, dynamic: list[str] | None = None) -> tuple[list[Shader], list[str]]:
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
    except SyntaxError as exc:
        return [], [f'{path.relative_to(ROOT)}:{exc.lineno}: Python syntax error: {exc.msg}']

    shaders: list[Shader] = []
    seen: set[tuple[int, int]] = set()
    if dynamic is None:
        dynamic = []

    def add_shader(node: ast.Constant, name: str, stage: str | None) -> None:
        if not isinstance(node.value, str) or '#version' not in node.value:
            return
        key = (node.lineno, node.col_offset)
        if key in seen:
            return
        seen.add(key)
        shaders.append(
            Shader(
                path=path,
                line=node.lineno,
                name=name,
                stage=stage,
                source=node.value.strip() + '\n',
            )
        )

    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and '#version' in node.value \
                and not isinstance(parents.get(id(node)), ast.JoinedStr):
            name, stage = _context(node, parents)
            add_shader(node, name, stage or _stage_from_source(node.value))
        elif isinstance(node, ast.JoinedStr) and any(
                isinstance(v, ast.Constant) and isinstance(v.value, str)
                and '#version' in v.value for v in node.values):
            name, _stage = _context(node, parents)
            dynamic.append(f'{path.relative_to(ROOT)}:{node.lineno} {name}')

    return shaders, []


def _context(node: ast.expr, parents: dict[int, ast.AST]) -> tuple[str, str | None]:
    """Name and stage implied by where a shader literal sits in the code."""
    fallback = f'string_at_{node.lineno}'
    child: ast.AST = node
    parent = parents.get(id(node))
    index: int | None = None
    while parent is not None:
        if isinstance(parent, ast.Assign):
            names = [n for t in parent.targets if (n := _target_name(t))]
            for t in parent.targets:
                if isinstance(t, (ast.Tuple, ast.List)) and index is not None \
                        and index < len(t.elts) and (n := _target_name(t.elts[index])):
                    names.insert(0, n)
            if names:
                return names[0], _stage_from_name(names[0])
            return fallback, None
        if isinstance(parent, ast.AnnAssign):
            name = _target_name(parent.target) or fallback
            return name, _stage_from_name(name)
        if isinstance(parent, ast.keyword):
            name = parent.arg or fallback
            return name, KEYWORD_STAGES.get(name) or _stage_from_name(name)
        if isinstance(parent, ast.Dict):
            for key, value in zip(parent.keys, parent.values):
                if value is child and isinstance(key, ast.Constant) \
                        and isinstance(key.value, str):
                    return key.value, _stage_from_name(key.value)
        if isinstance(parent, ast.Call) and child in parent.args:
            func = parent.func
            fname = func.attr if isinstance(func, ast.Attribute) else (
                func.id if isinstance(func, ast.Name) else '')
            pos = parent.args.index(child)  # type: ignore[arg-type]
            if fname == 'program' and pos < len(PROGRAM_POSITIONS):
                return f'program_arg{pos}', PROGRAM_POSITIONS[pos]
        if isinstance(parent, (ast.Tuple, ast.List)) and index is None:
            index = parent.elts.index(child)  # type: ignore[arg-type]
        if isinstance(parent, (ast.stmt, ast.Lambda)) and not isinstance(
                parent, (ast.Assign, ast.AnnAssign)):
            return fallback, None
        child, parent = parent, parents.get(id(parent))
    return fallback, None


def _iter_python_files(targets: list[Path]) -> list[Path]:
    files: list[Path] = []
    for target in targets:
        path = target if target.is_absolute() else ROOT / target
        if path.is_file() and path.suffix == '.py':
            files.append(path)
        elif path.is_dir():
            files.extend(
                p for p in path.rglob('*.py')
                if '.venv' not in p.parts and '__pycache__' not in p.parts
            )
    return sorted(set(files))


def _validate_shader(binary: str, shader: Shader, temp_root: Path) -> tuple[bool, str]:
    rel = shader.path.relative_to(ROOT)
    safe_stem = rel.as_posix().replace('/', '__').replace('.', '_')
    shader_path = temp_root / f'{safe_stem}__L{shader.line}_{shader.name}.{shader.stage}'
    shader_path.write_text(shader.source, encoding='utf-8')
    proc = subprocess.run(
        [binary, str(shader_path)],
        check=False,
        text=True,
        capture_output=True,
    )
    label = f'{rel}:{shader.line} {shader.name}.{shader.stage}'
    output = '\n'.join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
    return proc.returncode == 0, f'{label}\n{output}'.rstrip()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        'targets',
        nargs='*',
        default=list(DEFAULT_TARGETS),
        help='Python files or directories to scan (default: unicornviz drop-ins)',
    )
    parser.add_argument(
        '--validator',
        default='glslangValidator',
        help='Validator executable name or path',
    )
    parser.add_argument(
        '--strict',
        action='store_true',
        help='also fail on unknown-stage shaders and runtime-built (f-string) shaders',
    )
    args = parser.parse_args(argv)

    binary = shutil.which(args.validator)
    if binary is None:
        print(f'error: {args.validator!r} not found on PATH', file=sys.stderr)
        return 2

    missing = [t for t in args.targets
               if not (Path(t) if Path(t).is_absolute() else ROOT / t).exists()]
    if missing:
        print(f'error: target(s) not found: {", ".join(missing)}', file=sys.stderr)
        return 2

    files = _iter_python_files([Path(target) for target in args.targets])
    shaders: list[Shader] = []
    parse_errors: list[str] = []
    dynamic: list[str] = []
    for path in files:
        found, errors = _extract_from_file(path, dynamic)
        shaders.extend(found)
        parse_errors.extend(errors)

    skipped = [shader for shader in shaders if shader.stage is None]
    runnable = [shader for shader in shaders if shader.stage is not None]
    failures: list[str] = []

    with tempfile.TemporaryDirectory(prefix='unicornviz-glsl-') as temp_dir:
        temp_root = Path(temp_dir)
        for shader in runnable:
            ok, report = _validate_shader(binary, shader, temp_root)
            if not ok:
                failures.append(report)

    print(f'Scanned Python files: {len(files)}')
    print(f'Embedded GLSL shaders found: {len(shaders)}')
    print(f'Validated shaders: {len(runnable)}')
    print(f'Skipped unknown-stage shaders: {len(skipped)}')
    print(f'Runtime-built (f-string) shaders not validated: {len(dynamic)}')
    print(f'Python parse errors: {len(parse_errors)}')
    print(f'Validation failures: {len(failures)}')

    if skipped:
        print('\nSkipped shaders:')
        for shader in skipped:
            print(f' - {shader.path.relative_to(ROOT)}:{shader.line} {shader.name}')

    if dynamic:
        print('\nRuntime-built shaders (not validated):')
        for entry in dynamic:
            print(f' - {entry}')

    if parse_errors:
        print('\nPython parse errors:')
        for error in parse_errors:
            print(f' - {error}')

    if failures:
        print('\nValidation failures:')
        for failure in failures:
            print(f'\n{failure}')

    if failures or parse_errors:
        return 1
    if args.strict and (skipped or dynamic):
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
