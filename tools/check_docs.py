#!/usr/bin/env python3
"""Check the documentation SOP: metadata headers and relative links.

Usage: ``check_docs.py [--full] [--orphans] [--fail-on-orphans] [--warn-only]
[FILE.md ...]``

- Managed docs (``docs/planning``, ``debug``, ``audits``, ``marketing``,
  ``docs/adr``, top-level ``docs/*.md``, drop-in ``docs/`` and
  ``REFERENCE.md``) need ``Owner`` / ``Status`` / ``Last updated`` in their
  first 40 lines.
- Relative links must resolve (archived docs are exempt).
- ``--orphans`` also lists every ``docs/**/*.md`` not reachable from the
  root ``README.md`` through relative links, as a report that does not
  change the exit code.
- ``--fail-on-orphans`` runs the same reachability check and fails on any
  orphan (an error like the others, so ``--warn-only`` still downgrades it).
  The pre-commit docs-check hook passes it: every doc must be linked from an
  index page (tools audit 2026-11-25 B-P2-1; the standing orphans were
  indexed 2026-12-06).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
OWNER_RE = re.compile(r"^(?:\*\*)?Owner:(?:\*\*)?\s*\S+", re.IGNORECASE)
STATUS_RE = re.compile(r"^(?:\*\*)?Status:(?:\*\*)?\s*\S+", re.IGNORECASE)
UPDATED_RE = re.compile(r"^(?:\*\*)?Last updated:(?:\*\*)?\s*\S+", re.IGNORECASE)


def _is_managed_doc(path: Path) -> bool:
    rel = path.as_posix()
    if rel.startswith('docs/archive/'):
        return False
    if rel.startswith('docs/planning/'):
        return True
    if rel.startswith('docs/debug/'):
        return True
    if rel.startswith('docs/audits/'):
        return True
    if rel.startswith('docs/marketing/'):
        return True
    if rel.startswith('docs/adr/'):
        return True
    if rel.startswith('docs/') and rel.count('/') == 1:
        return True                   # top-level docs/*.md
    if rel.startswith('drop-ins/') and '/docs/scorecards/' in rel:
        return False                  # written by the scorecard tool on every run
    if rel.startswith('drop-ins/') and '/docs/' in rel:
        return True
    if rel == 'REFERENCE.md':
        return True
    return False


def _metadata_ok(text: str) -> bool:
    lines = [ln.strip() for ln in text.splitlines()[:40] if ln.strip()]
    has_owner = any(OWNER_RE.match(ln) for ln in lines)
    has_status = any(STATUS_RE.match(ln) for ln in lines)
    has_updated = any(UPDATED_RE.match(ln) for ln in lines)
    return has_owner and has_status and has_updated


def _link_targets(text: str) -> list[str]:
    return [m.group(1).strip() for m in LINK_RE.finditer(text)]


def _is_external_or_anchor(target: str) -> bool:
    lower = target.lower()
    if lower.startswith('http://') or lower.startswith('https://'):
        return True
    if lower.startswith('mailto:'):
        return True
    if target.startswith('#'):
        return True
    return False


def _check_links(path: Path, text: str) -> list[str]:
    errs: list[str] = []
    for target in _link_targets(text):
        if _is_external_or_anchor(target):
            continue

        path_part = target.split('#', 1)[0].strip()
        if not path_part:
            continue

        resolved = (path.parent / path_part).resolve()
        if not resolved.exists():
            errs.append(f'{path.as_posix()}: broken relative link target: {target}')
    return errs


def _all_doc_files() -> list[Path]:
    """Return all markdown files in docs/, drop-ins/*/docs/, and root-level docs."""
    roots = [
        ROOT / 'docs',
        ROOT / 'REFERENCE.md',
        ROOT / 'README.md',
    ]
    found: list[Path] = []
    for r in roots:
        if r.is_file():
            found.append(r)
        elif r.is_dir():
            found.extend(sorted(r.rglob('*.md')))
    for dropin_docs in sorted((ROOT / 'drop-ins').glob('*/docs')):
        found.extend(sorted(dropin_docs.rglob('*.md')))
    return found


def _orphans() -> list[str]:
    """Docs under ``docs/`` not reachable from the root README by relative links."""
    seen: set[Path] = set()
    stack = [(ROOT / 'README.md').resolve()]
    while stack:
        page = stack.pop()
        if page in seen or not page.is_file():
            continue
        seen.add(page)
        for target in _link_targets(page.read_text(encoding='utf-8', errors='replace')):
            if _is_external_or_anchor(target):
                continue
            path_part = target.split('#', 1)[0].strip()
            if path_part.endswith('.md'):
                stack.append((page.parent / path_part).resolve())
    return sorted(doc.relative_to(ROOT).as_posix()
                  for doc in (d.resolve() for d in (ROOT / 'docs').rglob('*.md'))
                  if doc not in seen)


def main(argv: list[str]) -> int:
    warn_only = '--warn-only' in argv
    full_scan = '--full' in argv
    if '--orphans' in argv:
        orphans = _orphans()
        print(f'docs not reachable from README.md: {len(orphans)}')
        for orphan in orphans:
            print(f' - {orphan}')

    if full_scan:
        files = [f.resolve() for f in _all_doc_files()]
    else:
        files = [Path(a).resolve() for a in argv if a.endswith('.md')]
    errors: list[str] = []
    if '--fail-on-orphans' in argv:
        errors.extend(f'{orphan}: not linked from any index page reachable from '
                      'README.md (add it to docs/README.md or a section index)'
                      for orphan in _orphans())

    for abs_path in files:
        try:
            rel_path = abs_path.relative_to(ROOT)
        except ValueError:
            continue

        if not rel_path.exists():
            continue

        try:
            text = rel_path.read_text(encoding='utf-8')
        except Exception as exc:
            errors.append(f'{rel_path.as_posix()}: unable to read file: {exc}')
            continue

        if _is_managed_doc(rel_path) and not _metadata_ok(text):
            errors.append(
                f'{rel_path.as_posix()}: missing metadata header '
                '(Owner, Status, Last updated in first 40 lines)'
            )

        # Archive docs intentionally contain links to moved/deleted files.
        if not rel_path.as_posix().startswith('docs/archive/'):
            errors.extend(_check_links(rel_path, text))

    if errors:
        if warn_only:
            print('docs-check warnings:')
        else:
            print('docs-check failed:')
        for err in errors:
            print(f' - {err}')
        return 0 if warn_only else 1

    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
