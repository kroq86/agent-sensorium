# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

"""Proof registry — register and check proof records in the ledger.

A proof is a time-bound record that a required precondition was satisfied
before a high-risk action. Each proof carries:
  - kind:       what was proven (current_snapshot, dry_run_passed, ...)
  - target:     what it was proven about (file path, API endpoint, resource id)
  - trust:      how it was established (self_reported | observed | verified)
  - input_hash: hash of the action input this proof covers (for binding)
  - data:       the actual evidence
"""
import hashlib
import json
from datetime import datetime, timezone, timedelta

from ..state.ledger import append

TTL_SECONDS = 600  # proofs expire after 10 minutes


def register_proof(
    project_root: str,
    kind: str,
    *,
    target: str = '',
    input_hash: str = '',
    trust: str = 'self_reported',
    data: dict | None = None,
) -> dict:
    now = datetime.now(timezone.utc)
    record: dict = {
        'kind': kind,
        'target': target,
        'input_hash': input_hash,
        'trust': trust,
        'expires_at': (now + timedelta(seconds=TTL_SECONDS)).isoformat(),
        'data': data or {},
    }
    append(project_root, 'proof', record)
    return record


def check_proofs(
    events: list[dict],
    required: list[str],
    target: str = '',
    cmd_hash: str = '',
) -> tuple[list[dict], list[str]]:
    """Return (satisfied_records, missing_kinds) for the required proof kinds.

    Takes an already-loaded `events` list rather than reading the ledger
    itself — the caller loads it once per invocation and reuses it across
    find_valid_grant/infer/check_proofs instead of re-reading the file each time.

    `satisfied_records` carries the full matching proof record (not just the
    kind name) so callers can pull evidence — e.g. the git-stash command behind
    a backup_exists proof — forward into a rollback pointer.

    target-scoped: proof must match target (or carry no target) to count.
    cmd_hash: for dry_run_passed, proof must carry the same canonical hash
              (or carry no hash, for backwards-compat with self_reported proofs).
    """
    now = datetime.now(timezone.utc)

    valid: dict[str, dict] = {}
    for e in events:
        if e.get('event') != 'proof':
            continue
        if datetime.fromisoformat(e.get('expires_at', '2000-01-01T00:00:00+00:00')) <= now:
            continue

        proof_target = e.get('target', '')
        if proof_target and target and proof_target != target:
            continue

        # dry_run_passed: if the stored proof has an input_hash, it must match
        # the canonical hash of the current command.
        if e['kind'] == 'dry_run_passed' and cmd_hash:
            proof_hash = e.get('input_hash', '')
            if proof_hash and proof_hash != cmd_hash:
                continue

        valid[e['kind']] = e

    satisfied = [valid[k] for k in required if k in valid]
    missing = [k for k in required if k not in valid]
    return satisfied, missing


def input_hash(tool_input: dict) -> str:
    """Stable short hash of tool input — used to bind dry_run_passed to a specific command."""
    canonical = json.dumps(tool_input, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]
