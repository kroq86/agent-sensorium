# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

from collections import Counter

from .state.ledger import read_all


def render(project_root: str) -> str:
    events = read_all(project_root)
    if not events:
        return 'No Sensorium events recorded.'

    blocked = [e for e in events if e['event'] == 'blocked']
    triggered = [e for e in events if e['event'] == 'sensor_triggered']
    tools_used = [e for e in events if e['event'] == 'tool_used']
    file_violations = [e for e in events if e['event'] == 'file_sensor_triggered']

    lines = ['=== Sensorium Audit Report ===', '']
    lines.append(f'Tools used:         {len(tools_used)}')
    lines.append(f'Sensors triggered:  {len(triggered)}')
    lines.append(f'Blocked actions:    {len(blocked)}')
    lines.append(f'File violations:    {len(file_violations)}')

    if blocked:
        lines += ['', '--- Blocked Actions ---']
        for b in blocked:
            ts = b.get('ts', '')[:19]
            lines.append(f'  {ts}  [{b["action"]}]  {b["tool"]}: {b.get("input", "")[:60]}')

    if file_violations:
        lines += ['', '--- File Sensor Violations ---']
        for v in file_violations:
            ts = v.get('ts', '')[:19]
            lines.append(f'  {ts}  [{v["sensor"]}]  {v["file"]}')
            if v.get('missing_patterns'):
                lines.append(f'    required: {v["missing_patterns"]}')

    if triggered:
        lines += ['', '--- Sensor Activity ---']
        counts = Counter(e.get('sensor') for e in triggered if e.get('sensor'))
        for sensor, count in counts.most_common():
            lines.append(f'  {sensor}: {count}x')

    return '\n'.join(lines)
