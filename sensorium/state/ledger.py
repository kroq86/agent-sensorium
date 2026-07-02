# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

"""Append-only fact ledger — the single source of world state.

Every event is a flat dict with a `ts` and `event` field plus type-specific
fields. This is the explicit event vocabulary; anything reading the ledger
(report.py, hooks/stop.py, proofs/*) should match one of these shapes rather
than inventing new field names for the same concept:

  tool_used             {session_id, tool, input}
  file_before            {session_id, file, hash}
  action_classified      {session_id, action, risk, tool, input}
  sensor_triggered       {session_id, sensor, action(block|warn), tool, input}
  file_sensor_triggered  {session_id, sensor, action(block|warn), file, after_hash, missing_patterns}
  blocked                {session_id, action, tool, input, reason, target?, missing?}
                         — `action` names the classifier rule or sensor.yaml
                           sensor that blocked; both sources write here so
                           report.py/stop.py have one shape to read.
  proof                  {kind, target, input_hash, trust, expires_at, data}
  grant                  {grant_id, action, target, cmd_hash, rollback_hint, expires_at}
  grant_consumed         {grant_id}
  grant_used             {session_id, grant_id, action, target, tool, input, rollback_hint}
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

# Cache dirs that have already been initialised in this process to avoid
# redundant mkdir syscalls on every append/snapshot call.
_initialised: set[str] = set()


def find_project_root(start: str) -> str:
    """Walk upward from `start` looking for an existing `.sensorium` directory.

    Keeps CLI commands (which see the real cwd) and hook invocations (which see
    the cwd Claude Code reports) resolving to the same ledger when one is nested
    under the other. Falls back to `start` when no `.sensorium` exists yet.
    """
    p = Path(start).resolve()
    for candidate in (p, *p.parents):
        if (candidate / '.sensorium').is_dir():
            return str(candidate)
    return str(p)


def state_dir(project_root: str) -> Path:
    d = Path(project_root) / '.sensorium'
    if project_root not in _initialised:
        d.mkdir(exist_ok=True)
        (d / 'snapshots').mkdir(exist_ok=True)
        _initialised.add(project_root)
    return d


def append(project_root: str, event_type: str, data: dict):
    record = {'ts': datetime.now(timezone.utc).isoformat(), 'event': event_type, **data}
    with open(state_dir(project_root) / 'state.jsonl', 'a') as f:
        f.write(json.dumps(record) + '\n')


def read_all(project_root: str) -> list[dict]:
    path = state_dir(project_root) / 'state.jsonl'
    if not path.exists():
        return []
    events = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                events.append(json.loads(line))
    return events


def snapshot_file(project_root: str, file_path: str, raw: bytes | None = None) -> str:
    """Save file snapshot keyed by content hash. Returns hex digest (16 chars).

    Pass `raw` when the caller has already read the file to avoid a second syscall.
    """
    fp = Path(file_path)
    if raw is None:
        if not fp.exists():
            return ''
        raw = fp.read_bytes()
    h = hashlib.sha256(raw).hexdigest()[:16]
    snap_path = state_dir(project_root) / 'snapshots' / f"{fp.name}.{h}"
    if not snap_path.exists():
        snap_path.write_bytes(raw)
    return h
