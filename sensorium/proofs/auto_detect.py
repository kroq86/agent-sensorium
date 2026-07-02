# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

"""Infer proofs from prior tool_used events in the current session.

Trust level is always 'observed' — Sensorium saw it happen.

Only called lazily, when the current action actually requires proofs (see
hooks/pretool.py) — most tool calls never match a proof-gated rule, so most
tool calls never trigger this scan at all.
"""
import re
from datetime import datetime, timezone, timedelta

from ..classifier.engine import classify
from ..classifier.normalizer import canonical_hash
from ..state.ledger import append

_READ_PATTERNS = [
    r'curl\s+(?!.*-X\s+(POST|PUT|DELETE|PATCH)).*https?://',
    r'kubectl\s+(get|describe|logs)\b',
    r'aws\s+\S+\s+(describe|list|get)\b',
    r'gcloud\s+\S+\s+(describe|list)\b',
    r'psql\b.*-c\s+SELECT\b',
    r'mysql\b.*-e\s+SELECT\b',
    r'git\s+(log|diff|show|status)\b',
    r'cat\s+\S+|head\s+\S+|tail\s+\S+',
]

_DRY_RUN_PATTERNS = [
    r'--dry-run\b',          # common flag; \b before -- never fires so drop it
    r'--dryrun\b',
    r'\bterraform\s+plan\b',
    r'\bkubectl\s+diff\b',
    r'\bansible\b.*--check\b',
    r'\bmake\b.*\s-n\b',
]

_TTL = 600


def infer(project_root: str, session_id: str, events: list[dict]) -> list[dict]:
    """Scan `events` for tool_used evidence and register observed proofs.

    Takes the events already loaded by the caller instead of reading the
    ledger itself. Returns the newly-registered proof records (event-shaped,
    as if freshly read back) so the caller can fold them into its in-memory
    view without a second ledger read.
    """
    now = datetime.now(timezone.utc)
    new_proofs: list[dict] = []

    # Track already-registered proofs to avoid duplicates.
    # dry_run_passed deduplicates by (kind, target, input_hash) because multiple
    # dry-runs for different commands may share the same (kind, target='').
    # All other kinds deduplicate by (kind, target) only.
    existing_generic: set[tuple[str, str]] = {
        (e['kind'], e.get('target', ''))
        for e in events
        if e.get('event') == 'proof'
        and e.get('kind') != 'dry_run_passed'
        and datetime.fromisoformat(e.get('expires_at', '2000-01-01T00:00:00+00:00')) > now
    }
    existing_dry_run: set[tuple[str, str, str]] = {
        (e['kind'], e.get('target', ''), e.get('input_hash', ''))
        for e in events
        if e.get('event') == 'proof'
        and e.get('kind') == 'dry_run_passed'
        and datetime.fromisoformat(e.get('expires_at', '2000-01-01T00:00:00+00:00')) > now
    }

    for e in events:
        if e.get('event') != 'tool_used' or e.get('session_id') != session_id:
            continue
        cmd = e.get('input', '')

        # current_snapshot — infer target from classifying the read command itself
        if any(re.search(p, cmd, re.IGNORECASE) for p in _READ_PATTERNS):
            action = classify('Bash', {'command': cmd})
            target = action.target if action else ''
            if ('current_snapshot', target) not in existing_generic:
                new_proofs.append(_observe(project_root, 'current_snapshot', target, now, cmd))
                existing_generic.add(('current_snapshot', target))

        # dry_run_passed — deduplicate by (kind, target, input_hash)
        if any(re.search(p, cmd, re.IGNORECASE) for p in _DRY_RUN_PATTERNS):
            action = classify('Bash', {'command': cmd})
            target = action.target if action else ''
            chash = canonical_hash(cmd)
            if ('dry_run_passed', target, chash) not in existing_dry_run:
                new_proofs.append(_observe(project_root, 'dry_run_passed', target, now, cmd,
                                            input_hash=chash))
                existing_dry_run.add(('dry_run_passed', target, chash))

        # backup_exists — git stash / cp -r backup / tar backup
        if re.search(r'\bgit\s+stash\b|\bcp\s+-r\b.*backup|\btar\b.*backup', cmd, re.IGNORECASE):
            if ('backup_exists', '') not in existing_generic:
                new_proofs.append(_observe(project_root, 'backup_exists', '', now, cmd))
                existing_generic.add(('backup_exists', ''))

    return new_proofs


def _observe(project_root: str, kind: str, target: str, now: datetime, cmd: str,
             input_hash: str = '') -> dict:
    record = {
        'kind': kind,
        'target': target,
        'input_hash': input_hash,
        'trust': 'observed',
        'expires_at': (now + timedelta(seconds=_TTL)).isoformat(),
        'data': {'inferred_from': cmd[:120]},
    }
    append(project_root, 'proof', record)
    return {'event': 'proof', **record}
