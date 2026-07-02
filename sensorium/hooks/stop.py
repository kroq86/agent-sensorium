# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

from dataclasses import dataclass

from ..state.ledger import read_all


@dataclass
class StopResult:
    has_issues: bool
    message: str = ''


def handle(project_root: str) -> StopResult:
    events = read_all(project_root)
    if not events:
        return StopResult(has_issues=False)

    blocked_cmds = [e for e in events if e['event'] == 'blocked']
    file_blocks = [
        e for e in events
        if e['event'] == 'file_sensor_triggered' and e.get('action') == 'block'
    ]
    warnings = [
        e for e in events
        if e['event'] in ('sensor_triggered', 'file_sensor_triggered')
        and e.get('action') == 'warn'
    ]

    if not blocked_cmds and not file_blocks and not warnings:
        return StopResult(has_issues=False)

    lines = ['\n[Sensorium] Session summary:']

    if blocked_cmds:
        lines.append(f'\nBlocked actions ({len(blocked_cmds)}):')
        for b in blocked_cmds:
            lines.append(f'  [{b["action"]}] {b["tool"]}: {b.get("input", "")[:80]}')

    if file_blocks:
        lines.append(f'\nFile sensor violations ({len(file_blocks)}):')
        for v in file_blocks:
            lines.append(f'  [{v["sensor"]}] {v["file"]}')
            if v.get('missing_patterns'):
                lines.append(f'    Required: {v["missing_patterns"]}')

    if warnings:
        lines.append(f'\nWarnings ({len(warnings)}):')
        for w in warnings:
            if w['event'] == 'file_sensor_triggered':
                lines.append(f'  [{w["sensor"]}] {w.get("file", "")}')
            else:
                lines.append(f'  [{w["sensor"]}] {w["tool"]}: {w.get("input", "")[:80]}')

    return StopResult(has_issues=True, message='\n'.join(lines))
