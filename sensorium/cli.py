# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

import json
import os
import sys

import click

from .state.ledger import find_project_root


@click.group()
def cli():
    """Sensorium — deterministic safety hooks for Claude Code."""
    pass


# ── Hook handlers ──────────────────────────────────────────────────────────────

@cli.group()
def hook():
    """Claude Code lifecycle hook handlers (called by hook config, not by humans)."""
    pass


@hook.command('pretool')
def pretool_cmd():
    """PreToolUse handler: classify action, run sensors, block or allow."""
    from .hooks.pretool import handle

    try:
        event = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    result = handle(event, find_project_root(event.get('cwd', os.getcwd())))

    if result.blocked:
        print(result.message, file=sys.stderr)
        sys.exit(2)

    sys.exit(0)


@hook.command('posttool')
def posttool_cmd():
    """PostToolUse handler: record delta, run file-content sensors."""
    from .hooks.posttool import handle

    try:
        event = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    handle(event, find_project_root(event.get('cwd', os.getcwd())))
    sys.exit(0)


@hook.command('stop')
def stop_cmd():
    """Stop handler: report unresolved issues for this session."""
    from .hooks.stop import handle

    try:
        event = json.load(sys.stdin)
        cwd = event.get('cwd', os.getcwd())
    except Exception:
        cwd = os.getcwd()

    result = handle(find_project_root(cwd))

    if result.has_issues:
        print(result.message)

    sys.exit(0)


# ── Proof management ──────────────────────────────────────────────────────────

@cli.group()
def proof():
    """Register and inspect proof records."""
    pass


@proof.command('register')
@click.argument('kind')
@click.option('--target', default='', help='What this proof is about (resource id, file path, ...)')
@click.option('--data', 'data_str', default='{}', help='JSON evidence for this proof')
def proof_register(kind, target, data_str):
    """Register a proof for the current project.

    \b
    sensorium proof register backup_exists
    sensorium proof register scope_declared --data '{"reason": "adding auth header only"}'
    sensorium proof register current_snapshot --target resource:123 --data @snapshot.json
    """
    from .proofs.registry import register_proof

    if data_str.startswith('@'):
        from pathlib import Path
        data_str = Path(data_str[1:]).read_text()

    try:
        data = json.loads(data_str)
    except json.JSONDecodeError as e:
        click.echo(f"--data is not valid JSON: {e}", err=True)
        sys.exit(1)

    register_proof(find_project_root(os.getcwd()), kind, target=target, trust='self_reported', data=data)
    scope = f' (target={target})' if target else ''
    click.echo(f"Proof registered: {kind}{scope}")


@proof.command('list')
def proof_list():
    """List unexpired proofs for the current project."""
    from datetime import datetime, timezone
    from .state.ledger import read_all

    now = datetime.now(timezone.utc)
    events = read_all(find_project_root(os.getcwd()))
    active = [
        e for e in events
        if e.get('event') == 'proof'
        and datetime.fromisoformat(e.get('expires_at', '2000-01-01T00:00:00+00:00')) > now
    ]

    if not active:
        click.echo('No active proofs.')
        return

    for p in active:
        target = f'  target={p["target"]}' if p.get('target') else ''
        inferred = ' [observed]' if p.get('trust') == 'observed' else ''
        click.echo(f"  {p['kind']}{inferred}{target}  expires={p['expires_at'][:19]}")


# ── User-facing commands ───────────────────────────────────────────────────────

@cli.command()
@click.argument('target', default='claude-code')
@click.option('--global', 'global_install', is_flag=True,
              help='Install to ~/.claude/settings.json instead of .claude/settings.json')
def init(target, global_install):
    """Install Sensorium hooks.

    \b
    sensorium init claude-code           # project-local .claude/settings.json
    sensorium init claude-code --global  # global ~/.claude/settings.json
    """
    if target != 'claude-code':
        click.echo(f"Unknown target: {target}. Only 'claude-code' is supported.", err=True)
        sys.exit(1)

    from .install.claude_code import install
    path = install(os.getcwd(), global_install=global_install)
    click.echo(f"Sensorium hooks installed → {path}")


@cli.command()
@click.option('--clear', is_flag=True, help='Clear the ledger after printing report')
def report(clear):
    """Show audit report for the current project."""
    from pathlib import Path
    from .report import render

    cwd = find_project_root(os.getcwd())
    click.echo(render(cwd))

    if clear:
        ledger = Path(cwd) / '.sensorium' / 'state.jsonl'
        if ledger.exists():
            ledger.unlink()
            click.echo('\nLedger cleared.')
