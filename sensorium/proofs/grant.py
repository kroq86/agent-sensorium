# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

"""One-time capability grants.

After all required proofs are satisfied, Sensorium issues a grant.
The grant authorises exactly one execution of the same action
(matched by action name, target, and canonical command hash).
Once consumed it cannot be reused — new proofs are required.

Consumed state is tracked append-only via grant_consumed events.
"""
import uuid
from datetime import datetime, timezone, timedelta

from ..state.ledger import append

GRANT_TTL = 300  # 5 minutes — shorter than proof TTL


def issue_grant(project_root: str, action_name: str, target: str, cmd_hash: str,
                 rollback_hint: str = '') -> str:
    """Write a grant event and return its grant_id.

    `rollback_hint` carries forward the evidence behind a satisfied
    backup_exists proof (e.g. the `git stash` command that created it) so the
    recovery path stays attached to the action instead of being a bare claim.
    """
    grant_id = uuid.uuid4().hex[:12]
    now = datetime.now(timezone.utc)
    append(project_root, 'grant', {
        'grant_id': grant_id,
        'action': action_name,
        'target': target,
        'cmd_hash': cmd_hash,
        'rollback_hint': rollback_hint,
        'expires_at': (now + timedelta(seconds=GRANT_TTL)).isoformat(),
    })
    return grant_id


def find_valid_grant(events: list[dict], action_name: str, target: str, cmd_hash: str) -> dict | None:
    """Return the full grant record for a valid, unconsumed, unexpired grant — or None.

    Takes an already-loaded `events` list rather than reading the ledger itself,
    so callers that already hold the events for this invocation don't pay for
    a second full-ledger read.
    """
    now = datetime.now(timezone.utc)

    consumed = {
        e['grant_id']
        for e in events
        if e.get('event') == 'grant_consumed'
    }

    for e in events:
        if e.get('event') != 'grant':
            continue
        if e.get('action') != action_name:
            continue
        if e.get('target') != target:
            continue
        if e.get('cmd_hash') != cmd_hash:
            continue
        expires = e.get('expires_at', '')
        if expires and datetime.fromisoformat(expires) <= now:
            continue
        if e['grant_id'] in consumed:
            continue
        return e

    return None


def consume_grant(project_root: str, grant_id: str):
    """Mark a grant as consumed (append-only)."""
    append(project_root, 'grant_consumed', {'grant_id': grant_id})
