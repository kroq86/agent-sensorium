# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

import sys
from pathlib import Path

from ..sensors.registry import load_sensors, match_posttool_file
from ..state import ledger


def handle(event: dict, project_root: str):
    tool_name = event.get('tool_name', '')
    tool_input = event.get('tool_input', {})
    session_id = event.get('session_id', '')

    ledger.append(project_root, 'tool_used', {
        'session_id': session_id,
        'tool': tool_name,
        'input': _input_summary(tool_name, tool_input),
    })

    if tool_name not in ('Edit', 'Write', 'MultiEdit'):
        return

    fp = tool_input.get('file_path', '')
    if not fp or not Path(fp).exists():
        return

    raw = Path(fp).read_bytes()
    content = raw.decode(errors='replace')
    after_hash = ledger.snapshot_file(project_root, fp, raw=raw)

    sensors = load_sensors(project_root)
    triggered = match_posttool_file(sensors, fp, content)

    for match in triggered:
        ledger.append(project_root, 'file_sensor_triggered', {
            'session_id': session_id,
            'sensor': match.name,
            'action': match.action,
            'file': fp,
            'after_hash': after_hash,
            'missing_patterns': match.missing_patterns,
        })
        print(f'\n[Sensorium] {match.action.upper()}: {match.message}', file=sys.stderr)
        if match.missing_patterns:
            print(f'  Required patterns missing: {match.missing_patterns}', file=sys.stderr)


def _input_summary(tool_name: str, tool_input: dict) -> str:
    if tool_name == 'Bash':
        return tool_input.get('command', '')[:200]
    if tool_name in ('Edit', 'Write', 'MultiEdit'):
        return tool_input.get('file_path', '')
    return str(tool_input)[:100]
