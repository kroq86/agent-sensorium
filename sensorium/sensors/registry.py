# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

_BUILTIN_SENSORS = Path(__file__).parent.parent.parent / 'sensors.yaml'
_sensors_cache: dict[str, list[dict]] = {}


@dataclass
class FileMatch:
    """Result of matching a sensor against file content. Separate from the sensor definition."""
    sensor: dict
    missing_patterns: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.sensor['name']

    @property
    def action(self) -> str:
        return self.sensor.get('action', 'warn')

    @property
    def message(self) -> str:
        return self.sensor.get('message', f"Sensor triggered: {self.name}").strip()


def load_sensors(project_root: str) -> list[dict]:
    if project_root in _sensors_cache:
        return _sensors_cache[project_root]

    sensors: list[dict] = []
    for path in (_BUILTIN_SENSORS, Path(project_root) / '.sensorium' / 'sensors.yaml'):
        if path.exists():
            with open(path) as f:
                data = yaml.safe_load(f) or {}
            sensors.extend(data.get('sensors', []))

    _sensors_cache[project_root] = sensors
    return sensors


def match_pretool(sensors: list[dict], tool_name: str, tool_input: dict) -> list[dict]:
    """Return sensor dicts triggered by a PreToolUse event."""
    triggered = []
    match_text = _pretool_text(tool_name, tool_input)
    if match_text is None:
        return []

    for sensor in sensors:
        if tool_name not in sensor.get('tools', []):
            continue
        if not _any_match(sensor.get('patterns', []), match_text):
            continue
        if _any_match(sensor.get('unless', []), match_text):
            continue
        triggered.append(sensor)

    return triggered


def match_posttool_file(sensors: list[dict], file_path: str, content: str) -> list[FileMatch]:
    """Return FileMatch results for sensors triggered by file content after an edit."""
    triggered = []

    for sensor in sensors:
        file_globs = sensor.get('on_file_change', [])
        if not file_globs:
            continue

        fname = Path(file_path).name
        if not any(fnmatch.fnmatch(file_path, g) or fnmatch.fnmatch(fname, g) for g in file_globs):
            continue

        block_patterns = sensor.get('block_if_contains', [])
        if block_patterns and _any_match(block_patterns, content, multiline=True):
            triggered.append(FileMatch(sensor=sensor))
            continue

        require_patterns = sensor.get('require_contains', [])
        if require_patterns:
            missing = [p for p in require_patterns
                       if not re.search(p, content, re.IGNORECASE | re.MULTILINE)]
            if missing:
                triggered.append(FileMatch(sensor=sensor, missing_patterns=missing))

    return triggered


def _pretool_text(tool_name: str, tool_input: dict) -> Optional[str]:
    if tool_name == 'Bash':
        return tool_input.get('command', '')
    if tool_name in ('Edit', 'Write', 'MultiEdit'):
        return tool_input.get('file_path', '')
    return None


def _any_match(patterns: list[str], text: str, multiline: bool = False) -> bool:
    flags = re.IGNORECASE | (re.MULTILINE if multiline else 0)
    return any(re.search(p, text, flags) for p in patterns)
