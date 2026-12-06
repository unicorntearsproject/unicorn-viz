"""Run the tests relevant to the files being committed.

Why this exists
---------------
pre-commit stashes unstaged changes so hooks see only what is being
committed.  ``git stash`` reverts *regular files* but does **not** revert
*submodule working-tree contents*, so in a tree where several sessions work
concurrently the hook ends up running HEAD's copy of a test file against a
newer submodule -- a pairing that exists nowhere on disk.  Tests coupled to
in-flight drop-in code then fail for reasons that have nothing to do with the
commit.

Running only the tests that cover the changed files makes that hybrid almost
never matter: a commit touching effects does not run detector tests at all.
The full suite still runs before anything leaves the machine, via the
pre-push hook (see .pre-commit-config.yaml).

Anything that can plausibly affect the whole app -- core runtime, the audio
pipeline, shared test fixtures, dependencies -- falls back to the full suite.

A test is selected when its filename shares a distinctive token with the
changed file, **or** when its source refers to the changed file: it imports
the module (``unicornviz.x.y`` / ``from unicornviz.x import y``) or names
the file by path (``'tools' / 'install' / 'lib.sh'``).  A core module under
``unicornviz/`` (effects excepted) that no test selects this way runs the
full suite rather than nothing.  A deleted file or a submodule pointer bump
in the index also runs the full suite (pre-commit never passes those as
file names, so they are read from ``git diff --cached``).
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TESTS = REPO / 'tests'

# Touching any of these can move behaviour anywhere, so run everything.
BROAD_PREFIXES = (
    'unicornviz/app.py', 'unicornviz/config.py', 'unicornviz/hotkeys.py',
    'unicornviz/overlays.py', 'unicornviz/vj_api.py', 'unicornviz/playlist.py',
    'unicornviz/dropins.py', 'unicornviz/paths.py', 'unicornviz/midi.py',
    'unicornviz/audio/', 'unicornviz/effects/base.py',
    'unicornviz/effects/registry.py',
    'tests/conftest.py', 'requirements.txt', 'pyproject.toml',
    '.pre-commit-config.yaml',
)
# Cheap global guards worth running for any Python change.
ALWAYS = ('test_effects_consolidation.py', 'test_registry_browser_entries.py')
# Changed files of these kinds are matched against the tests.
SOURCE_SUFFIXES = ('.py', '.sh', '.ps1', '.bat', '.json', '.yml', '.yaml', '.toml')


def _tokens(path: str) -> set[str]:
    stem = Path(path).stem.lower()
    return {t for t in stem.replace('-', '_').split('_') if len(t) >= 4}


def _distinctive(available: list[str]) -> set[str]:
    """Tokens rare enough across test filenames to be worth matching on.

    Without this, a generic word carries the match: "audio" in
    audio_bass_machine.py pulls in every test_audio_*.py, including the
    capture/device suites that have nothing to do with an effect.

    The cut is proportional, not a fixed count: a well-covered subsystem can
    legitimately own a handful of test files ("projectm" owns five), so a flat
    threshold would discard exactly the tokens worth matching on.
    """
    counts: dict[str, int] = {}
    for name in available:
        for tok in _tokens(name):
            counts[tok] = counts.get(tok, 0) + 1
    cut = max(6, len(available) // 12)
    return {tok for tok, n in counts.items() if n <= cut}


def _refers_to(path: str, source: str) -> bool:
    """True when a test's source imports or names the changed file."""
    p = Path(path)
    if path.startswith('unicornviz/') and p.suffix == '.py':
        parts = list(p.with_suffix('').parts)
        if parts[-1] == '__init__':
            parts.pop()
        module = '.'.join(parts)
        if re.search(rf'(?<![\w.]){re.escape(module)}(?!\w)', source):
            return True
        if len(parts) > 1:
            parent, leaf = '.'.join(parts[:-1]), parts[-1]
            for m in re.finditer(
                    rf'from\s+{re.escape(parent)}\s+import\s+(\([^)]*\)|[^\n]*)',
                    source):
                if re.search(rf'\b{re.escape(leaf)}\b', m.group(1)):
                    return True
    if path in source:
        return True
    quoted = f"'{p.name}'" in source or f'"{p.name}"' in source
    parent_dir = p.parent.name
    return quoted and (not parent_dir or parent_dir in source)


def _test_sources() -> dict[str, str]:
    return {p.name: p.read_text(encoding='utf-8', errors='replace')
            for p in sorted(TESTS.glob('test_*.py'))}


def select(changed: list[str], staged_broad: bool = False) -> list[str] | None:
    """Return test paths to run, or None meaning 'run everything'.

    ``staged_broad`` is True when the index holds a deletion or a submodule
    pointer bump (see :func:`_staged_broad`).
    """
    rel = [c.replace('\\', '/') for c in changed]
    if staged_broad or any(c.startswith(BROAD_PREFIXES) for c in rel):
        return None

    chosen: set[str] = set()
    for c in rel:
        if c.startswith('tests/') and Path(c).name.startswith('test_'):
            chosen.add(c)                       # a test changed: run it
    if not any(c.endswith(SOURCE_SUFFIXES) for c in rel):
        return []                               # docs/assets only

    sources = _test_sources()
    available = sorted(sources)
    useful = _distinctive(available)
    for c in rel:
        if not c.endswith(SOURCE_SUFFIXES) or c.startswith('tests/'):
            continue
        matched = {f'tests/{name}' for name, text in sources.items()
                   if _refers_to(c, text)}
        toks = _tokens(c) & useful if c.endswith('.py') else set()
        for name in available:
            if toks & _tokens(name):
                matched.add(f'tests/{name}')
        if (not matched and c.startswith('unicornviz/') and c.endswith('.py')
                and not c.startswith('unicornviz/effects/')):
            return None                         # core module no test covers
        chosen |= matched
    if any(c.endswith('.py') for c in rel):
        for name in ALWAYS:
            if (TESTS / name).exists():
                chosen.add(f'tests/{name}')
    return sorted(chosen)


def _staged_broad() -> bool:
    """True when the index deletes a file or moves a submodule pointer.

    pre-commit passes neither as a file name, so ask git directly.  Outside
    a repository (or with git missing) this is False.
    """
    try:
        out = subprocess.run(['git', 'diff', '--cached', '--raw', '--no-renames'],
                             cwd=REPO, capture_output=True, text=True,
                             timeout=30, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    for line in out.splitlines():
        fields = line.split('\t', 1)[0].split()
        if len(fields) < 5:
            continue
        old_mode, new_mode, status = fields[0].lstrip(':'), fields[1], fields[4]
        if status.startswith('D') or '160000' in (old_mode, new_mode):
            return True
    return False


def main(argv: list[str]) -> int:
    changed = argv[1:]
    targets = select(changed, staged_broad=_staged_broad())
    if targets is None:
        print('pytest: broad change detected — running the full suite')
        cmd = [sys.executable, '-m', 'pytest', '-q']
    elif not targets:
        print('pytest: no source changes — skipping')
        return 0
    else:
        print(f'pytest: {len(targets)} targeted file(s) for {len(changed)} changed path(s)')
        for t in targets:
            print(f'  {t}')
        cmd = [sys.executable, '-m', 'pytest', '-q', *targets]
    return subprocess.call(cmd, cwd=REPO)


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
