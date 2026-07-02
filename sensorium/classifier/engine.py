# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import yaml

_RULES_PATH = Path(__file__).parent / 'rules.yaml'
_rules_cache: list[dict] | None = None


@dataclass
class ActionClass:
    name: str
    risk: str
    message: str
    target: str = ''
    required_proofs: list[str] = field(default_factory=list)
    unconditional_block: bool = False


def classify(tool_name: str, tool_input: dict) -> Optional[ActionClass]:
    """Return the first matching action class with a resolved target, or None."""
    match_text = _match_text(tool_name, tool_input)
    if match_text is None:
        return None

    for rule in _load_rules():
        if tool_name not in rule.get('match', {}).get('tools', []):
            continue
        pattern = rule.get('match', {}).get('pattern', '')
        if pattern and not re.search(pattern, match_text, re.IGNORECASE):
            continue
        unless = rule.get('unless', '')
        if unless and re.search(unless, match_text, re.IGNORECASE):
            continue

        name = rule['name']
        risk = rule.get('risk', 'medium')
        message = rule.get('message', '').strip()
        unconditional = rule.get('unconditional_block', False)

        # A multi-argument `rm` can bury a catastrophic target behind an
        # innocuous first one — e.g. `rm -rf tests/ patches/ plan/ ~/`, the
        # exact shape of a real incident that wiped a user's home directory.
        # If ANY argument is catastrophic, treat the whole command as
        # unconditional regardless of which rule matched or where the
        # dangerous argument sits in the list.
        if name.startswith('filesystem.') and tool_name == 'Bash' and not unconditional:
            targets = _extract_rm_targets(tool_input.get('command', ''))
            if any(_is_catastrophic_rm_target(t) for t in targets):
                name = 'filesystem.wipe'
                risk = 'critical'
                message = (
                    'Catastrophic filesystem wipe — one of the arguments to `rm` '
                    'is `/`, `~`, or `*`. No proof overrides this.'
                )
                unconditional = True

        return ActionClass(
            name=name,
            risk=risk,
            message=message,
            target=_resolve_target(tool_name, tool_input, name),
            required_proofs=rule.get('required_proofs', []),
            unconditional_block=unconditional,
        )

    return None


def _resolve_target(tool_name: str, tool_input: dict, action_name: str) -> str:
    """Extract a stable target identifier from tool input.

    Returns empty string when no meaningful target can be extracted.
    Empty target means proofs are matched globally (no target restriction).
    """
    if tool_name in ('Edit', 'Write', 'MultiEdit'):
        return tool_input.get('file_path', '')

    cmd = tool_input.get('command', '')

    if action_name.startswith('external_api'):
        m = re.search(r'https?://[^\s\'"&?]+', cmd)
        if m:
            try:
                p = urlparse(m.group(0))
                return f"{p.netloc}{p.path}".rstrip('/')
            except Exception:
                return m.group(0)

    if action_name.startswith('infra.'):
        # kubectl <verb> <resource-type> <name>
        m = re.search(r'kubectl\s+\w+\s+(\w[\w/-]*)\s+(\S+)', cmd)
        if m:
            return f"{m.group(1)}/{m.group(2)}"
        # kubectl <verb> -f <file>
        m = re.search(r'kubectl\s+\w+\s+-f\s+(\S+)', cmd)
        if m:
            return m.group(1)
        # aws resource ARN / s3 path
        for part in cmd.split():
            if part.startswith(('s3://', 'arn:')):
                return part
        if re.search(r'\bterraform\b', cmd):
            return 'terraform'

    if action_name.startswith('git.'):
        return 'git:repo'

    if action_name.startswith('filesystem.'):
        # Join every target instead of just the first — a proof scoped to
        # one argument of a multi-target `rm` must not authorise the others.
        return ' '.join(_extract_rm_targets(cmd))

    if action_name.startswith('db.'):
        # psql -d dbname or mysql -D dbname
        m = re.search(r'(?:-d|-D)\s+(\S+)', cmd)
        if m:
            return f"db:{m.group(1)}"

    return ''


_RM_COMMAND_SEP = re.compile(r';|&&|\|\||\||`|\n')
_RM_REDIRECT = re.compile(r'^\d*(>{1,2}|<)')


def _extract_rm_targets(cmd: str) -> list[str]:
    """Return every non-flag argument to `rm`, in order.

    Skips every flag token — combined (-rf), split (-r -f), or long-form
    (--recursive --force) — regardless of order, instead of assuming the
    single argument right after -rf is the only path. Returning every
    argument (not just the first) matters for two things: catastrophic-target
    detection when the dangerous argument isn't first, and proof scoping —
    a proof for one argument of a multi-target rm must not authorise the rest.

    Stops at the next shell command separator (;, &&, ||, |, backtick,
    newline) so a chained `rm ... ; echo done` doesn't pull the rest of the
    line in as bogus "targets", and drops fd-redirection tokens like `2>&1`.
    This is still text splitting, not a shell parser — good enough to narrow
    the target, not a guarantee against every quoting edge case.
    """
    m = re.search(r'\brm\b(.*)', cmd)
    if not m:
        return []
    tail = _RM_COMMAND_SEP.split(m.group(1), maxsplit=1)[0]
    return [
        t for t in tail.split()
        if t != '--' and not t.startswith('-') and not _RM_REDIRECT.match(t)
    ]


def _is_catastrophic_rm_target(token: str) -> bool:
    """True for `/`, `~`, `~/`, `*` — with or without a trailing slash."""
    return token.rstrip('/') in ('', '~', '*')


def _load_rules() -> list[dict]:
    global _rules_cache
    if _rules_cache is None:
        with open(_RULES_PATH) as f:
            _rules_cache = yaml.safe_load(f).get('action_classes', [])
    return _rules_cache


def _match_text(tool_name: str, tool_input: dict) -> Optional[str]:
    if tool_name == 'Bash':
        return tool_input.get('command', '')
    if tool_name in ('Edit', 'Write', 'MultiEdit'):
        return tool_input.get('file_path', '')
    return None
