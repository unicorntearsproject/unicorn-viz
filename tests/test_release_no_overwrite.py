"""Release scripts must never replace an artifact that is already published.

Regression tests for tools audit 2026-11-25 A-P1-1 / A-P1-2: rebuilding a
version that already sits in the release archive overwrote the tarball,
rewrote SHA256SUMS in place and deleted the previous Windows zip.
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

_PACKAGING = Path(__file__).resolve().parents[1] / 'tools' / 'packaging'
_VERSION = '0.0.1-overwritetest'


def _digests(folder: Path) -> dict[str, str]:
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.iterdir())
        if p.is_file()
    }


def _release(dest: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(_PACKAGING / 'release.sh'),
            '--dest', str(dest),
            '--formats', 'source',
            '--version', _VERSION,
            '--allow-dirty',
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def test_release_refuses_to_rebuild_a_published_version(tmp_path: Path) -> None:
    first = _release(tmp_path)
    assert first.returncode == 0, first.stderr
    out = tmp_path / _VERSION
    before = _digests(out)
    assert f'unicorn-viz-{_VERSION}.tar.gz' in before and 'SHA256SUMS' in before

    second = _release(tmp_path)
    assert second.returncode != 0
    assert 'already exists' in second.stderr
    assert _digests(out) == before


def test_windows_build_refuses_an_existing_zip_before_doing_any_work(
    tmp_path: Path,
) -> None:
    existing = tmp_path / f'UnicornViz-Portable-{_VERSION}-win-x64.zip'
    existing.write_bytes(b'earlier build')

    result = subprocess.run(
        [
            str(_PACKAGING / 'build_windows_portable.sh'),
            '--version', _VERSION,
            '--output-dir', str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode != 0
    assert 'already exists' in result.stderr
    assert existing.read_bytes() == b'earlier build'
    assert [p.name for p in tmp_path.iterdir()] == [existing.name]
