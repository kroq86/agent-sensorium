# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

from dataclasses import dataclass

from ..classifier.engine import classify
from ..classifier.normalizer import canonical_hash
from ..proofs.auto_detect import infer as infer_proofs
from ..proofs.grant import consume_grant, find_valid_grant, issue_grant
from ..proofs.registry import check_proofs
from ..sensors.registry import load_sensors, match_pretool
from ..state import ledger

_HOW_TO: dict[str, str] = {
    'current_snapshot':     'Fetch the current state of the target (read/describe/get), then:\n    sensorium proof register current_snapshot',
    'dry_run_passed':       'Run the command with --dry-run (or equivalent) and verify it exits 0.\n    Sensorium auto-detects this from the prior tool_used record.',
    'rollback_registered':  'Register a rollback plan:\n    sensorium proof register rollback_registered --data \'{"restore": "..."}\'',
    'backup_exists':        'Create a backup or stash first:\n    git stash  — Sensorium auto-detects git stash, or:\n    sensorium proof register backup_exists',
    'scope_declared':       'Declare the scope of this change:\n    sensorium proof register scope_declared --data \'{"reason": "..."}\'',
    'field_delta_computed': 'Compute a field-level diff and register it:\n    sensorium proof register field_delta_computed --data \'{"changed_fields": [...]}\'',
    'precondition_declared':'Declare the expected current state (etag/hash/version):\n    sensorium proof register precondition_declared --data \'{"etag": "..."}\'',
}


@dataclass
class Decision:
    blocked: bool
    message: str = ''


def handle(event: dict, project_root: str) -> Decision:
    tool_name = event.get('tool_name', '')
    tool_input = event.get('tool_input', {})
    session_id = event.get('session_id', '')
    summary = _input_summary(tool_name, tool_input)

    cmd = tool_input.get('command', '') if tool_name == 'Bash' else ''
    chash = canonical_hash(cmd) if cmd else ''

    # Sensor source 1: sensors.yaml (builtin + project) Bash-pattern sensors —
    # simple predicate -> block/warn, no ledger read needed.
    decision = _check_project_sensors(project_root, tool_name, tool_input, session_id, summary)
    if decision is not None:
        return decision

    # Sensor source 2: classifier/rules.yaml action-classes — risk-scored,
    # proof-gated blocking. Only touches the ledger when an action actually
    # requires proofs.
    decision = _check_classifier_action(project_root, tool_name, tool_input, session_id, summary, chash)
    if decision is not None:
        return decision

    # Snapshot file before edit so PostToolUse can diff
    if tool_name in ('Edit', 'Write', 'MultiEdit'):
        fp = tool_input.get('file_path', '')
        if fp:
            before = ledger.snapshot_file(project_root, fp)
            ledger.append(project_root, 'file_before', {
                'session_id': session_id,
                'file': fp,
                'hash': before,
            })

    ledger.append(project_root, 'tool_used', {
        'session_id': session_id,
        'tool': tool_name,
        'input': summary,
    })

    return Decision(blocked=False)


def _check_project_sensors(project_root: str, tool_name: str, tool_input: dict,
                            session_id: str, summary: str) -> Decision | None:
    """sensors.yaml sensors: a bare pattern/unless predicate over the command
    or file path, with no proof-gating. Returns a blocking Decision, or None
    to let the classifier gate run next."""
    sensors = load_sensors(project_root)
    for sensor in match_pretool(sensors, tool_name, tool_input):
        sensor_action = sensor.get('action', 'warn')
        ledger.append(project_root, 'sensor_triggered', {
            'session_id': session_id,
            'sensor': sensor['name'],
            'action': sensor_action,
            'tool': tool_name,
            'input': summary,
        })
        if sensor_action == 'block':
            ledger.append(project_root, 'blocked', {
                'session_id': session_id,
                'action': sensor['name'],
                'tool': tool_name,
                'input': summary,
                'reason': 'sensor',
            })
            return Decision(blocked=True, message=_fmt_sensor_block(sensor))
    return None


def _check_classifier_action(project_root: str, tool_name: str, tool_input: dict,
                              session_id: str, summary: str, chash: str) -> Decision | None:
    """classifier/rules.yaml action-classes: unconditional blocks, or
    proof-gated blocks that need ledger evidence (grants/proofs). The ledger
    is read at most once here, and only when the matched action actually
    requires proofs — most tool calls never match a rule here at all."""
    action = classify(tool_name, tool_input)
    if action is None:
        return None

    ledger.append(project_root, 'action_classified', {
        'session_id': session_id,
        'action': action.name,
        'risk': action.risk,
        'tool': tool_name,
        'input': summary,
    })

    if action.unconditional_block:
        ledger.append(project_root, 'blocked', {
            'session_id': session_id,
            'action': action.name,
            'tool': tool_name,
            'input': summary,
            'reason': 'unconditional',
        })
        return Decision(blocked=True, message=_fmt_unconditional(action))

    if not action.required_proofs:
        return None

    events = ledger.read_all(project_root)

    # Fast path: consume an existing grant and allow immediately
    grant = find_valid_grant(events, action.name, action.target, chash)
    if grant:
        consume_grant(project_root, grant['grant_id'])
        ledger.append(project_root, 'grant_used', {
            'session_id': session_id,
            'grant_id': grant['grant_id'],
            'action': action.name,
            'target': action.target,
            'tool': tool_name,
            'input': summary,
            'rollback_hint': grant.get('rollback_hint', ''),
        })
        return None

    new_proofs = infer_proofs(project_root, session_id, events)
    events = events + new_proofs

    satisfied, missing = check_proofs(
        events, action.required_proofs,
        target=action.target,
        cmd_hash=chash,
    )
    if missing:
        ledger.append(project_root, 'blocked', {
            'session_id': session_id,
            'action': action.name,
            'target': action.target,
            'tool': tool_name,
            'input': summary,
            'reason': 'missing_proofs',
            'missing': missing,
        })
        return Decision(blocked=True, message=_fmt_proof_block(action, missing))

    # All proofs satisfied — issue a one-time grant for the next run, carrying
    # forward the backup_exists evidence as a rollback pointer instead of
    # discarding it once the gate opens.
    rollback_hint = next(
        (p.get('data', {}).get('inferred_from') or p.get('data', {}).get('restore', '')
         for p in satisfied if p.get('kind') == 'backup_exists'),
        '',
    )
    issue_grant(project_root, action.name, action.target, chash, rollback_hint=rollback_hint)
    return None


def _fmt_sensor_block(sensor: dict) -> str:
    name = sensor['name']
    message = sensor.get('message', f'Sensor triggered: {name}').strip()
    return f"[Sensorium] BLOCKED — {name}\n{message}"


def _fmt_unconditional(action) -> str:
    return (
        f"[Sensorium] BLOCKED — {action.name} (risk={action.risk})\n"
        f"{action.message}"
    )


def _fmt_proof_block(action, missing: list[str]) -> str:
    target_flag = f" --target '{action.target}'" if action.target else ''
    lines = [f"[Sensorium] BLOCKED — {action.name} (risk={action.risk})"]
    if action.target:
        lines.append(f"Target: {action.target}")
    lines += [action.message, f"\nMissing proofs ({len(missing)}/{len(action.required_proofs)}):"]
    for i, kind in enumerate(missing, 1):
        how = _HOW_TO.get(kind, f'sensorium proof register {kind}{target_flag}')
        how = how.replace(
            f'sensorium proof register {kind}',
            f'sensorium proof register {kind}{target_flag}',
        )
        lines.append(f"\n  {i}. {kind}\n    {how.replace(chr(10), chr(10) + '    ')}")
    lines.append("\nRetry the original command once all proofs are registered.")
    return '\n'.join(lines)


def _input_summary(tool_name: str, tool_input: dict) -> str:
    if tool_name == 'Bash':
        return tool_input.get('command', '')[:200]
    if tool_name in ('Edit', 'Write', 'MultiEdit'):
        return tool_input.get('file_path', '')
    return str(tool_input)[:100]
