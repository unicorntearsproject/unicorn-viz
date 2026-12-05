"""The one-line installer only runs helper scripts it can verify.

Regression tests for tools audit 2026-11-25, A-P1-3: ``install.sh`` sourced a
downloaded ``lib.sh``, and ``lib.sh`` ran a downloaded ``fetch_runtime.sh``,
with no checksum.  Both are now pinned to a sha256 embedded in the script
that fetches them.  No network: the "download" is a ``file://`` URL.
"""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def _tool():
    spec = importlib.util.spec_from_file_location(
        'update_install_checksums_under_test',
        _ROOT / 'tools' / 'update_install_checksums.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_embedded_checksums_match_the_helper_scripts() -> None:
    """Fails when lib.sh or fetch_runtime.sh changed without re-pinning:
    run ``python tools/update_install_checksums.py``."""
    assert _tool().stale() == []


def _standalone_install(tmp_path: Path, lib_text: str) -> subprocess.CompletedProcess[str]:
    """Run a lone copy of install.sh against a fake 'release host' directory."""
    host = tmp_path / 'host'
    (host / 'tools' / 'install').mkdir(parents=True)
    (host / 'tools' / 'install' / 'lib.sh').write_text(lib_text, encoding='utf-8')
    alone = tmp_path / 'alone'
    alone.mkdir()
    shutil.copy(_ROOT / 'install.sh', alone / 'install.sh')
    return subprocess.run(
        ['bash', str(alone / 'install.sh'), '--help'],
        cwd=alone, capture_output=True, text=True, check=False, timeout=60,
        env={'PATH': '/usr/bin:/bin', 'HOME': str(tmp_path),
             'UV_BOOTSTRAP_BASE_URL': host.as_uri()},
    )


def test_a_tampered_library_is_refused_before_it_runs(tmp_path: Path) -> None:
    marker = tmp_path / 'ran'
    evil = f'touch {marker}\n' + (_ROOT / 'tools' / 'install' / 'lib.sh').read_text()

    result = _standalone_install(tmp_path, evil)

    assert result.returncode != 0
    assert 'does not match this install.sh' in result.stderr
    assert not marker.exists()


def test_the_published_library_is_accepted(tmp_path: Path) -> None:
    result = _standalone_install(
        tmp_path, (_ROOT / 'tools' / 'install' / 'lib.sh').read_text())

    assert result.returncode == 0, result.stderr
    assert 'does not match' not in result.stderr
