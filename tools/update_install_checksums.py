#!/usr/bin/env python3
"""Keep the one-line installer's embedded checksums in step with its helpers.

``install.sh`` downloads ``tools/install/lib.sh`` when it is run on its own,
and ``lib.sh`` downloads ``tools/packaging/fetch_runtime.sh``.  Each is
verified against a sha256 embedded in the script that fetches it, so the
chain is: ``fetch_runtime.sh`` -> hash in ``lib.sh`` -> hash in
``install.sh``.  Run this after editing either helper:

    python tools/update_install_checksums.py          # rewrite both hashes
    python tools/update_install_checksums.py --check  # exit 1 if stale

``tests/test_install_bootstrap_checksums.py`` runs the check, so a stale
hash fails the suite rather than breaking installs in the field.
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import os
import re
import sys
from pathlib import Path

log = logging.getLogger('update_install_checksums')

ROOT = Path(__file__).resolve().parents[1]
#: (file holding the hash, variable name, file the hash describes); in order.
CHAIN = (
    (ROOT / 'tools' / 'install' / 'lib.sh', 'UV_FETCH_RUNTIME_SHA256',
     ROOT / 'tools' / 'packaging' / 'fetch_runtime.sh'),
    (ROOT / 'install.sh', 'BOOTSTRAP_LIB_SHA256',
     ROOT / 'tools' / 'install' / 'lib.sh'),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _embedded(holder: Path, variable: str) -> tuple[str, re.Match[str]]:
    match = re.search(rf'^(\s*{variable}=")([0-9a-f]{{64}})(")$',
                      holder.read_text(encoding='utf-8'), flags=re.MULTILINE)
    if match is None:
        raise SystemExit(f'{holder}: no {variable}="<64 hex>" line found')
    return match.group(2), match


def stale() -> list[str]:
    """Return one message per embedded hash that does not match its file."""
    problems = []
    for holder, variable, target in CHAIN:
        have, _ = _embedded(holder, variable)
        want = _sha256(target)
        if have != want:
            problems.append(
                f'{holder.relative_to(ROOT)}: {variable} is {have[:12]}..., '
                f'but {target.relative_to(ROOT)} hashes to {want[:12]}...')
    return problems


def update() -> int:
    """Rewrite stale hashes, in chain order.  Returns the number changed."""
    changed = 0
    for holder, variable, target in CHAIN:
        have, match = _embedded(holder, variable)
        want = _sha256(target)
        if have == want:
            continue
        text = holder.read_text(encoding='utf-8')
        text = text[:match.start(2)] + want + text[match.end(2):]
        tmp = holder.with_name(holder.name + '.tmp')
        tmp.write_text(text, encoding='utf-8')
        os.chmod(tmp, holder.stat().st_mode)
        os.replace(tmp, holder)
        log.info('%s: %s updated', holder.relative_to(ROOT), variable)
        changed += 1
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--check', action='store_true',
                        help='report stale hashes and exit 1; change nothing')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    if args.check:
        problems = stale()
        for line in problems:
            log.error('%s', line)
        if problems:
            log.error('run: python tools/update_install_checksums.py')
        return 1 if problems else 0
    update()
    return 0


if __name__ == '__main__':
    sys.exit(main())
