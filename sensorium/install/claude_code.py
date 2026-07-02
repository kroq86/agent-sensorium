# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

import json
import shutil
import sys
from pathlib import Path


def _sensorium_bin() -> str:
    """Return absolute path to the sensorium binary so hooks work regardless of PATH."""
    found = shutil.which('sensorium')
    if found:
        return found
    # Fallback: derive from the running interpreter's Scripts/bin directory
    scripts = Path(sys.executable).parent
    for name in ('sensorium', 'sensorium.exe'):
        candidate = scripts / name
        if candidate.exists():
            return str(candidate)
    return 'sensorium'  # last resort — user must ensure PATH


def _hooks(bin_path: str) -> dict:
    return {
        "PreToolUse": [
            {
                "matcher": "Bash|Edit|Write|MultiEdit",
                "hooks": [{"type": "command", "command": f"{bin_path} hook pretool"}],
            }
        ],
        "PostToolUse": [
            {
                "matcher": "Bash|Edit|Write|MultiEdit",
                "hooks": [{"type": "command", "command": f"{bin_path} hook posttool"}],
            }
        ],
        "Stop": [
            {
                "hooks": [{"type": "command", "command": f"{bin_path} hook stop"}]
            }
        ],
    }


def install(project_root: str, global_install: bool = False) -> str:
    if global_install:
        settings_path = Path.home() / '.claude' / 'settings.json'
    else:
        settings_path = Path(project_root) / '.claude' / 'settings.json'

    settings_path.parent.mkdir(parents=True, exist_ok=True)

    if settings_path.exists():
        with open(settings_path) as f:
            settings = json.load(f)
    else:
        settings = {}

    hooks = settings.setdefault('hooks', {})
    hook_config = _hooks(_sensorium_bin())

    for event, config in hook_config.items():
        existing = hooks.setdefault(event, [])
        existing_cmds = {
            h.get('command', '')
            for group in existing
            for h in group.get('hooks', [])
        }
        if not any('sensorium' in cmd for cmd in existing_cmds):
            existing.extend(config)

    with open(settings_path, 'w') as f:
        json.dump(settings, f, indent=2)

    return str(settings_path)
