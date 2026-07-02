# Copyright (C) 2026 KO <djkroq@gmail.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
# This file is part of Sensorium. See LICENSE for full license text.

"""Canonical command normalization for proof binding.

Two commands should share the same canonical hash when they represent
the same intended mutation — one just has dry-run markers and one does not.
"""
import hashlib
import re

# Flags that mark a dry-run on an otherwise identical apply command.
_DRY_FLAGS = [
    r'\s+--dry-run\b',
    r'\s+--dryrun\b',
    r'\s+--check\b',   # ansible
]

# Verb substitutions: semantic dry-run commands → their apply equivalent.
# Pattern must match at word boundary after the base binary.
_VERB_SUBS = [
    # kubectl diff -f x  → kubectl apply -f x
    (r'^(kubectl\s+)diff\b', r'\1apply'),
    # terraform plan [opts]  → terraform apply [opts]
    (r'^(terraform\s+)plan\b', r'\1apply'),
    # make -n target  → make target
    (r'^(make\s+)-n\b', r'\1'),
]


def normalize(cmd: str) -> str:
    """Return canonical form of a command for hash-based proof binding."""
    result = cmd.strip()

    # Strip dry-run flags first
    for pattern in _DRY_FLAGS:
        result = re.sub(pattern, '', result, flags=re.IGNORECASE)

    # Apply semantic verb substitutions
    for pattern, replacement in _VERB_SUBS:
        result = re.sub(pattern, replacement, result, count=1, flags=re.IGNORECASE)

    # Collapse extra whitespace introduced by removals
    result = re.sub(r'  +', ' ', result).strip()
    return result


def canonical_hash(cmd: str) -> str:
    """SHA-256[:16] of the normalized command."""
    return hashlib.sha256(normalize(cmd).encode()).hexdigest()[:16]
