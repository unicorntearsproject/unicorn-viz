"""
App-root path resolution for Unicorn Viz.

Provides ``APP_ROOT`` (the project root directory) and ``resolve_path()``, a
helper that resolves relative path strings/objects against APP_ROOT instead of
the process working directory.

This module is intentionally dependency-free (no unicornviz imports) so it can
be imported early in startup without triggering circular imports.

Usage::

    from unicornviz.paths import APP_ROOT, resolve_path

    font = resolve_path("assets/fonts/font8x16.bin")   # → APP_ROOT/assets/…
    cfg  = resolve_path("/etc/my-config.toml")         # → absolute, unchanged
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _resolve_app_root() -> Path:
    """Return the app root, honoring the ``UNICORNVIZ_APP_ROOT`` override.

    Packaged installs place the ``unicornviz`` package inside a bundled runtime's
    site-packages, separate from the shipped ``assets/`` tree, so the default
    "two levels up from this file" would point at site-packages instead of the
    install prefix.  Such installers export ``UNICORNVIZ_APP_ROOT`` to pin asset
    resolution to the prefix that actually contains ``assets/``.  When unset
    (development / source checkouts) the root is the directory two levels up from
    this file: ``unicornviz/paths.py`` → ``unicornviz/`` → project root.
    """
    override = os.environ.get('UNICORNVIZ_APP_ROOT')
    if override:
        return Path(override).resolve()
    return Path(__file__).resolve().parents[1]


APP_ROOT: Path = _resolve_app_root()


def resolve_path(rel_path: str | Path) -> Path:
    """Resolve *rel_path* against :data:`APP_ROOT`.

    Absolute paths are returned unchanged.  Relative paths are resolved
    relative to the project root regardless of the process working directory,
    so the app works correctly when launched from any directory (menu
    shortcuts, systemd units, packaged installs, etc.).
    """
    p = Path(rel_path)
    return p if p.is_absolute() else APP_ROOT / p


def user_state_dir() -> Path:
    """Per-user base folder for what the app writes when APP_ROOT is read-only.

    Linux/BSD: ``$XDG_STATE_HOME/unicorn-viz`` (default ``~/.local/state``);
    Windows: ``%LOCALAPPDATA%\\UnicornViz``; macOS:
    ``~/Library/Application Support/UnicornViz``.  The log fallback in
    ``unicornviz.__main__`` is ``<this>/logs`` (macOS keeps
    ``~/Library/Logs/UnicornViz``).
    """
    home = Path.home()
    if sys.platform == 'win32':
        base = os.environ.get('LOCALAPPDATA') or str(home / 'AppData' / 'Local')
        return Path(base) / 'UnicornViz'
    if sys.platform == 'darwin':
        return home / 'Library' / 'Application Support' / 'UnicornViz'
    base = os.environ.get('XDG_STATE_HOME') or str(home / '.local' / 'state')
    return Path(base) / 'unicorn-viz'


def _can_write_under(path: Path) -> bool:
    """True when *path* exists writable, or its nearest existing ancestor is a
    writable directory (so it could be created).  Creates nothing."""
    for candidate in (path, *path.parents):
        if candidate.exists():
            return candidate.is_dir() and os.access(candidate, os.W_OK | os.X_OK)
    return False


def resolve_writable_path(rel_path: str | Path, *, is_dir: bool = False) -> Path:
    """Resolve a path the app writes to (runtime state, recordings, screenshots).

    Exactly :func:`resolve_path` whenever that location can be written, so a
    source checkout or a per-user install behaves as before.  An rpm/deb
    prefix (``/opt/unicorn-viz``) or an all-users Windows install is not
    writable by a normal user (tools audit 2026-11-25 A-P2-13); a *relative*
    path then lands under :func:`user_state_dir` instead, keeping its relative
    layout.  Absolute paths are the operator's choice and never redirected.
    Nothing is created, moved or migrated here.  *is_dir* says the path is
    the folder written into rather than a file.
    """
    p = Path(rel_path)
    preferred = resolve_path(p)
    if p.is_absolute():
        return preferred
    if _can_write_under(preferred if is_dir else preferred.parent):
        if is_dir or not preferred.exists() or os.access(preferred, os.W_OK):
            return preferred
    return user_state_dir() / p
