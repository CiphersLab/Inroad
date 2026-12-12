"""Carrying an install over from Sellbird (or Harvey, its older name).

People run Inroad from a clone and update with ``git pull``. A clone made
before the rename has its files under the old names (``sellbird.local.yaml``,
``data/sellbird.db`` and its log, or the Harvey-era equivalents), and may set
``SELLBIRD_*`` / ``HARVEY_*`` environment variables. This module moves those
across once, quietly and safely, so an update never looks like lost data:

- A file is renamed only when nothing exists under the new name. Nothing of
  the user's is overwritten or deleted; a conflict is reported and left for a
  person. (A dead process's pidfile is the one thing removed.)
- Nothing moves while an old-name process is still running from this folder,
  because it would keep writing to the old files.
- ``SELLBIRD_X`` and ``HARVEY_X`` are honoured when ``INROAD_X`` is unset, and
  never win over it.

The file moves are kept permanently: someone may pull years from now. The
``sellbird`` and ``harvey`` commands are the temporary shims.
"""

from __future__ import annotations

import os
from pathlib import Path

from inroad.paths import PROJECT_ROOT

# Old path → new path, relative to the project root. Newest first, so a
# Sellbird-era install is preferred over a Harvey-era one when both exist.
# SQLite's -wal and -shm files belong to the database and move with it, or
# recent writes are lost.
FILES = [
    ("sellbird.local.yaml", "inroad.local.yaml"),
    ("sellbird.yaml", "inroad.yaml"),
    ("data/sellbird.db", "data/inroad.db"),
    ("data/sellbird.db-wal", "data/inroad.db-wal"),
    ("data/sellbird.db-shm", "data/inroad.db-shm"),
    ("data/sellbird.log", "data/inroad.log"),
    ("harvey.local.yaml", "inroad.local.yaml"),
    ("harvey.yaml", "inroad.yaml"),
    ("data/harvey.db", "data/inroad.db"),
    ("data/harvey.db-wal", "data/inroad.db-wal"),
    ("data/harvey.db-shm", "data/inroad.db-shm"),
    ("data/harvey.log", "data/inroad.log"),
]
OLD_PIDS = ("data/sellbird.pid", "data/harvey.pid")
# Left when files moved, so the dashboard can say "Sellbird is now Inroad"
# once, for people who only ever open the dashboard and never see the terminal.
WELCOMES = ("data/renamed-from-sellbird", "data/renamed-from-harvey")
ENV_PREFIXES_OLD = ("SELLBIRD_", "HARVEY_")
ENV_PREFIX_NEW = "INROAD_"


def adopt_legacy_env(environ=os.environ) -> list[str]:
    """Copy each old-prefix variable to its ``INROAD_`` counterpart where that
    is unset. Returns the new names it set, so a command can mention them once."""
    adopted = []
    for name, value in list(environ.items()):
        for old_prefix in ENV_PREFIXES_OLD:
            if not name.startswith(old_prefix):
                continue
            new = ENV_PREFIX_NEW + name[len(old_prefix):]
            if new not in environ:
                environ[new] = value
                adopted.append(new)
            break
    return sorted(adopted)


def _old_process_running(root: Path) -> tuple[str, int] | None:
    from inroad.pidfile import pid_alive, read_pid
    for rel in OLD_PIDS:
        pid = read_pid(root / rel)
        if pid and pid_alive(pid):
            return rel, pid
    return None


def migrate_files(root: Path = PROJECT_ROOT) -> list[str]:
    """Rename this install's pre-rename files. Returns one line per thing done
    or left alone, for the caller to show; empty when there was nothing."""
    pending = [(root / old, root / new) for old, new in FILES if (root / old).exists()]
    if not pending:
        return []
    running = _old_process_running(root)
    if running:
        rel, pid = running
        old_name = "Sellbird" if "sellbird" in rel else "Harvey"
        return [f"{old_name} is still running here (process {pid}). Stop it, then run "
                f"Inroad again to move its files over."]
    notes = []
    for old, new in pending:
        # Forward slashes on every OS, so the notes read the same as the docs.
        old_name, new_name = old.relative_to(root).as_posix(), new.relative_to(root).as_posix()
        if new.exists():
            notes.append(f"Left {old_name} alone: {new_name} already exists. "
                         f"Compare them and keep the one you want.")
            continue
        try:
            old.rename(new)
        except OSError as e:
            notes.append(f"Couldn't move {old_name} to {new_name}: {e.strerror or e}")
            continue
        notes.append(f"Moved {old_name} to {new_name}.")
    if any(n.startswith("Moved ") for n in notes):
        _leave_welcome(root)
    # A stale pidfile from a stopped old process means nothing now.
    for rel in OLD_PIDS:
        stale = root / rel
        if stale.exists():
            try:
                stale.unlink()
            except OSError:
                pass
    return notes


def _leave_welcome(root: Path) -> None:
    for rel in WELCOMES:
        try:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("An older install's files moved to Inroad's names. "
                                    "The dashboard says so once, then deletes this.\n",
                                    encoding="utf-8")
            return
        except OSError:
            continue  # only a notice; never let it stop a run


def welcome_pending(root: Path | None = None) -> bool:
    """True until the dashboard's "Sellbird is now Inroad" notice is dismissed."""
    base = root or PROJECT_ROOT
    return any((base / rel).exists() for rel in WELCOMES)


def dismiss_welcome(root: Path | None = None) -> None:
    base = root or PROJECT_ROOT
    for rel in WELCOMES:
        try:
            (base / rel).unlink(missing_ok=True)
        except OSError:
            pass
