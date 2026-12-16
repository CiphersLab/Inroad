"""Usage accounting helpers.

Inroad's usage ledger is built entirely from its OWN model calls on its
configured brain (Claude, Codex or OpenCode): every call goes through the
Brain, which writes one usage_events row tagged with the provider, agent and
task (see inroad/brain.py). That path is the single source of truth — it never
sees, and never records, your other Claude Code, Codex or OpenCode sessions.

(An earlier version also scanned every transcript in the Claude config
directory to "backfill" usage. That pulled in unrelated projects' sessions
and polluted Inroad's numbers, so it was removed: Inroad tracks only what
Inroad does.)

This module now holds just the shared location helper the quota client
needs.
"""

import os
from pathlib import Path


def claude_config_dir() -> Path:
    """Claude Code's config directory (honors CLAUDE_CONFIG_DIR)."""
    override = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".claude"
