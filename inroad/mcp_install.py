"""`inroad mcp install|uninstall [claude|codex|opencode]`: register the MCP
server with the user's coding agent.

These are the user's own config files, shared with everything else they run,
so the rules are strict:

- Show the exact change first, and apply it only on a yes (or `--yes`).
- Touch only our entry. A server named Inroad that this command didn't
  write is refused and nothing changes. In Codex's TOML "ours" is proven by
  the marker comment just above our table.
- Files: back up, write a temp file, atomic replace, re-read and verify that
  only our entry moved. If it didn't check out, restore the original.
- Claude Code: the `claude` CLI does the writing when it exists (Claude Code
  rewrites ~/.claude.json while it runs). Detection always reads the file,
  because `claude mcp get` prints human text, not data.
- Codex is touched only by an explicit `inroad mcp install codex`. Inroad's
  own Codex brain keeps its private CODEX_HOME; nothing here touches it.
- OpenCode's config is JSONC, so it is edited by splicing text around our one
  member and checked by parsing with comments ignored; V1 (`mcp.<name>`) and
  V2 (`mcp.servers.<name>`) are both understood.

The entry holds no token: the MCP server reads the agent token from the home
folder (INROAD_HOME) at runtime.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal, Mapping

from inroad.paths import HOME_ENV, PROJECT_ROOT
from inroad.workspace_home import NotOnHosted, require_self_hosted

SERVER_NAME = "inroad"
# The MCP entry this project wrote before the rename. Recognised as ours so an
# upgrade replaces it instead of leaving a dead server behind; never written.
LEGACY_SERVER_NAMES = ("sellbird",)
ALL_SERVER_NAMES = (SERVER_NAME, *LEGACY_SERVER_NAMES)
CODEX_MARKER = ("# Added by Inroad (inroad mcp install). "
                "Remove with: inroad mcp uninstall codex")
LEGACY_CODEX_MARKERS = (
    "# Added by Sellbird (sellbird mcp install). Remove with: sellbird mcp uninstall codex",
)

CLIENT_NAMES = {"claude": "Claude Code", "claude_desktop": "Claude desktop",
                "codex": "Codex", "opencode": "OpenCode"}
RESTART_CLAUDE = "If Claude Code is open, restart it."
RESTART_DESKTOP = ("Quit Claude desktop completely (Cmd+Q on a Mac, File > Exit on Windows) "
                   "and open it again to load it.")

REFUSE_NO_CLAUDE = ("Claude Code isn't installed here (no `claude` command "
                    "and no ~/.claude.json).")
REFUSE_BAD_JSON = "~/.claude.json isn't valid JSON, so it was left alone."
REFUSE_FOREIGN_CLAUDE = ("~/.claude.json already has a Inroad server that this "
                         "command didn't add. Edit it yourself, or remove it and run this again.")
REFUSE_BAD_TOML = "~/.codex/config.toml isn't valid TOML, so it was left alone."
REFUSE_FOREIGN_CODEX = ("~/.codex/config.toml already has a Inroad server that this "
                        "command didn't add. Edit it yourself, or remove it and run this again.")
VERIFY_FAILED = "The change didn't check out, so your original file was restored."
NOT_TTY = "Nothing was changed. Re-run with --yes to apply."
CLAUDE_LABEL = "~/.claude.json"
CODEX_LABEL = "~/.codex/config.toml"
DESKTOP_LABEL = "claude_desktop_config.json"
REFUSE_NO_DESKTOP = "Claude desktop isn't installed here (no Claude settings folder)."
REFUSE_BAD_DESKTOP_JSON = "Claude desktop's claude_desktop_config.json isn't valid JSON, so it was left alone."
REFUSE_FOREIGN_DESKTOP = ("Claude desktop's claude_desktop_config.json already has a Inroad server "
                          "that this command didn't add. Edit it yourself, or remove it and run this again.")


def _symlink_refusal(label: str) -> str:
    return (f"{label} is a symlink, so it was left alone. Add the entry to the file it "
            f"points to yourself (inroad mcp install --print shows it).")


def _unreadable(label: str, err: OSError) -> str:
    return f"{label} couldn't be read ({err.strerror or type(err).__name__}), so it was left alone."


class InstallError(Exception):
    """The change couldn't be made. The message is safe to show."""


class InstallVerifyFailed(InstallError):
    """The written file didn't check out; the original was put back."""


@dataclass(frozen=True)
class PlannedChange:
    client: Literal["claude", "claude_desktop", "codex", "opencode"]
    # add / replace / remove edit the file at `path`; cli runs `argv` (after
    # `pre_argv`, when an older entry of ours has to go first).
    action: Literal["add", "replace", "remove", "none", "refuse", "cli"]
    path: Path | None
    preview: str
    reason: str = ""
    argv: tuple[str, ...] = ()
    pre_argv: tuple[str, ...] = ()
    # The entry being replaced, as JSON: a failed `claude mcp` add puts it
    # back, and `inroad connect` warns when it used another folder.
    old_json: str = ""
    # OpenCode only: "v2" (mcp.servers.<name>) or "v1" (mcp.<name>).
    schema: str = ""


def server_entry() -> dict:
    # -P: the client's working folder never goes on sys.path, so a `inroad/`
    # folder there (a Inroad checkout) can't stand in for this package.
    return {"command": sys.executable, "args": ["-P", "-m", "inroad", "mcp"],
            "env": {HOME_ENV: str(PROJECT_ROOT)}}


def is_ours(entry) -> bool:
    """Launched as `python [-P] -m inroad mcp` (or the old sellbird) or
    `inroad mcp`: written by this command."""
    if not isinstance(entry, dict):
        return False
    args = entry.get("args") or []
    if not isinstance(args, list):
        return False
    if args[-3:] in (["-m", "inroad", "mcp"], ["-m", "sellbird", "mcp"]):
        return True
    command = str(entry.get("command") or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    return command.removesuffix(".exe") in ALL_SERVER_NAMES and args == ["mcp"]


def _entries(mapping) -> list[tuple[str, object]]:
    """(name, entry) for every name this project may have written, new first."""
    if not isinstance(mapping, dict):
        return []
    return [(name, mapping[name]) for name in ALL_SERVER_NAMES if name in mapping]


def _foreign(entries) -> bool:
    return any(not is_ours(entry) for _, entry in entries)


def _current(entries):
    """The entry to show as current: the new name if present, else the old one."""
    if not entries:
        return None
    for name, entry in entries:
        if name == SERVER_NAME:
            return entry
    return entries[0][1]


def _same(entry) -> bool:
    """Equal to ours. Claude's CLI stores "type": "stdio", the default."""
    if not isinstance(entry, dict):
        return False
    if entry.get("type") == "stdio":
        entry = {k: v for k, v in entry.items() if k != "type"}
    return entry == server_entry()


def _prefixed(sign: str, text: str) -> list[str]:
    return [f"{sign} {line}" if line else sign for line in text.splitlines()]


# ── Claude Code ──

def _claude_path(home: Path) -> Path:
    return Path(home) / ".claude.json"


def _read_json_config(path: Path, label: str, bad: str) -> tuple[dict | None, str]:
    """(document, refusal). A missing file is an empty document."""
    if path.is_symlink():
        return None, _symlink_refusal(label)           # never replace a link with a file
    if not path.exists():
        return {}, ""
    try:
        doc = json.loads(_text(path.read_bytes()))
    except OSError as e:
        return None, _unreadable(label, e)
    except (ValueError, UnicodeDecodeError):
        return None, bad
    if not isinstance(doc, dict) or not isinstance(doc.get("mcpServers", {}), dict):
        return None, bad
    return doc, ""


def _read_claude(path: Path) -> tuple[dict | None, str]:
    return _read_json_config(path, CLAUDE_LABEL, REFUSE_BAD_JSON)


def _claude_entry_preview(old, new) -> str:
    lines = []
    if old is not None:
        lines += _prefixed("-", json.dumps({SERVER_NAME: old}, indent=2))
    if new is not None:
        lines += _prefixed("+", json.dumps({SERVER_NAME: new}, indent=2))
    return "\n".join(lines)


def _usable_cli(found: str | None) -> str | None:
    """The `claude` command, when it can take our JSON as one argument. On
    Windows an npm install is a .cmd shim, which runs through cmd.exe and can
    mangle quotes: then the file is edited directly instead, the same careful way."""
    if found and found.lower().endswith((".cmd", ".bat")):
        return None
    return found


def _claude_cli_argv(claude: str, verb: str, entry: dict | None = None) -> tuple[str, ...]:
    if verb == "add":
        return (claude, "mcp", "add-json", "--scope", "user", SERVER_NAME,
                json.dumps(server_entry() if entry is None else entry))
    return (claude, "mcp", "remove", SERVER_NAME, "--scope", "user")


def plan_claude(*, home: Path, which=shutil.which, runner=subprocess.run) -> PlannedChange:
    """What installing for Claude Code would do. Reads only; never runs `claude`."""
    path = _claude_path(home)
    found = which("claude")
    if not found and not path.exists():
        return PlannedChange("claude", "refuse", None, "", REFUSE_NO_CLAUDE)
    claude = _usable_cli(found)
    doc, refusal = _read_claude(path)
    if refusal:
        return PlannedChange("claude", "refuse", path, "", refusal)
    entries = _entries(doc.get("mcpServers", {}))
    current = _current(entries)
    if _foreign(entries):
        return PlannedChange("claude", "refuse", path, "", REFUSE_FOREIGN_CLAUDE)
    if (len(entries) == 1 and entries[0][0] == SERVER_NAME and current is not None
            and _same(current)):
        return PlannedChange("claude", "none", path, "")
    # A pre-rename entry is replaced by editing the file (the `claude mcp`
    # path can remove only one name); a clean install still uses the CLI.
    if claude and not any(name != SERVER_NAME for name, _ in entries):
        argv = _claude_cli_argv(claude, "add")
        pre = _claude_cli_argv(claude, "remove") if current is not None else ()
        preview = "\n".join([_claude_entry_preview(current, server_entry()), "Runs:"]
                            + [shlex.join(a) for a in (pre, argv) if a])
        return PlannedChange("claude", "cli", path, preview, argv=argv, pre_argv=pre,
                             old_json=json.dumps(current) if current is not None else "")
    action = "add" if not entries else "replace"
    return PlannedChange("claude", action, path,
                         _claude_entry_preview(current, server_entry()),
                         old_json=json.dumps(current) if current is not None else "")


def plan_uninstall_claude(*, home: Path, which=shutil.which,
                          runner=subprocess.run) -> PlannedChange:
    path = _claude_path(home)
    found = which("claude")
    if not found and not path.exists():
        return PlannedChange("claude", "refuse", None, "", REFUSE_NO_CLAUDE)
    claude = _usable_cli(found)
    doc, refusal = _read_claude(path)
    if refusal:
        return PlannedChange("claude", "refuse", path, "", refusal)
    entries = _entries(doc.get("mcpServers", {}))
    current = _current(entries)
    if current is None:
        return PlannedChange("claude", "none", path, "",
                             "Inroad isn't set up for Claude Code; nothing to remove.")
    if _foreign(entries):
        return PlannedChange("claude", "refuse", path, "", REFUSE_FOREIGN_CLAUDE)
    if claude and not any(name != SERVER_NAME for name, _ in entries):
        argv = _claude_cli_argv(claude, "remove")
        preview = "\n".join([_claude_entry_preview(current, None), "Runs:", shlex.join(argv)])
        return PlannedChange("claude", "cli", path, preview, argv=argv,
                             old_json=json.dumps(current))
    return PlannedChange("claude", "remove", path, _claude_entry_preview(current, None),
                         old_json=json.dumps(current))


def _claude_new_text(action: str, text: str, foreign: str = REFUSE_FOREIGN_CLAUDE) -> str:
    doc = json.loads(text) if text else {}
    servers = doc.setdefault("mcpServers", {})
    if _foreign(_entries(servers)):
        raise InstallError(foreign)                    # appeared since the preview
    for name in ALL_SERVER_NAMES:
        servers.pop(name, None)
    if action != "remove":
        servers[SERVER_NAME] = server_entry()
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def _claude_parts(text: str) -> tuple[dict, object]:
    """(document without our entry, our entry or None)."""
    doc = json.loads(text) if text else {}
    servers = dict(doc.get("mcpServers") or {})
    ours = _current(_entries(servers))
    for name in ALL_SERVER_NAMES:
        servers.pop(name, None)
    rest = {k: v for k, v in doc.items() if k != "mcpServers"}
    if servers:
        rest["mcpServers"] = servers
    return rest, ours


# ── Claude desktop ──
#
# The desktop app reads its local MCP servers from one JSON file, with the same
# "mcpServers" shape as ~/.claude.json. It has no CLI, so the file is edited
# the same careful way: merge, back up, write atomically, re-read, verify.

def desktop_config_path(*, env: Mapping[str, str], home: Path,
                        platform: str = sys.platform) -> Path:
    home = Path(home)
    if platform == "darwin":
        folder = home / "Library" / "Application Support" / "Claude"
    elif platform == "win32":
        folder = _msix_folder(env, home) or (
            Path(env["APPDATA"]) / "Claude" if env.get("APPDATA")
            else home / "AppData" / "Roaming" / "Claude")
    else:
        folder = Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "Claude"
    return folder / "claude_desktop_config.json"


def _msix_folder(env: Mapping[str, str], home: Path) -> Path | None:
    """The Microsoft Store build keeps its settings in its own package folder:
    %LOCALAPPDATA%\\Packages\\Claude_<id>\\LocalCache\\Roaming\\Claude. Used
    when exactly one such folder exists."""
    local = Path(env.get("LOCALAPPDATA") or Path(home) / "AppData" / "Local")
    found = [f for f in sorted((local / "Packages").glob("Claude_*"))
             if (f / "LocalCache" / "Roaming" / "Claude").is_dir()]
    return found[0] / "LocalCache" / "Roaming" / "Claude" if len(found) == 1 else None


def desktop_detected(*, env: Mapping[str, str], home: Path, platform: str = sys.platform) -> bool:
    """Claude desktop has run here: its settings folder exists."""
    return desktop_config_path(env=env, home=home, platform=platform).parent.is_dir()


def plan_claude_desktop(*, env: Mapping[str, str], home: Path,
                        platform: str = sys.platform) -> PlannedChange:
    path = desktop_config_path(env=env, home=home, platform=platform)
    if not path.parent.is_dir():
        return PlannedChange("claude_desktop", "refuse", None, "", REFUSE_NO_DESKTOP)
    doc, refusal = _read_json_config(path, DESKTOP_LABEL, REFUSE_BAD_DESKTOP_JSON)
    if refusal:
        return PlannedChange("claude_desktop", "refuse", path, "", refusal)
    entries = _entries(doc.get("mcpServers", {}))
    current = _current(entries)
    if _foreign(entries):
        return PlannedChange("claude_desktop", "refuse", path, "", REFUSE_FOREIGN_DESKTOP)
    if (len(entries) == 1 and entries[0][0] == SERVER_NAME and current is not None
            and _same(current)):
        return PlannedChange("claude_desktop", "none", path, "")
    return PlannedChange("claude_desktop", "add" if not entries else "replace", path,
                         _claude_entry_preview(current, server_entry()),
                         old_json=json.dumps(current) if current is not None else "")


def plan_uninstall_claude_desktop(*, env: Mapping[str, str], home: Path,
                                  platform: str = sys.platform) -> PlannedChange:
    path = desktop_config_path(env=env, home=home, platform=platform)
    if not path.parent.is_dir():
        return PlannedChange("claude_desktop", "refuse", None, "", REFUSE_NO_DESKTOP)
    doc, refusal = _read_json_config(path, DESKTOP_LABEL, REFUSE_BAD_DESKTOP_JSON)
    if refusal:
        return PlannedChange("claude_desktop", "refuse", path, "", refusal)
    entries = _entries(doc.get("mcpServers", {}))
    current = _current(entries)
    if current is None:
        return PlannedChange("claude_desktop", "none", path, "",
                             "Inroad isn't set up for Claude desktop; nothing to remove.")
    if _foreign(entries):
        return PlannedChange("claude_desktop", "refuse", path, "", REFUSE_FOREIGN_DESKTOP)
    return PlannedChange("claude_desktop", "remove", path, _claude_entry_preview(current, None),
                         old_json=json.dumps(current))


# ── Codex ──

_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
_HEADER = re.compile(r"^\s*\[")
_OUR_HEADER = re.compile(
    r"""^\s*\[\s*mcp_servers\s*\.\s*"""
    r"""(inroad|"inroad"|'inroad'|sellbird|"sellbird"|'sellbird')\s*\]\s*(#.*)?$""")
_CODEX_MARKERS = (CODEX_MARKER, *LEGACY_CODEX_MARKERS)


def _codex_path(env: Mapping[str, str], home: Path) -> Path:
    return Path(env.get("CODEX_HOME") or Path(home) / ".codex") / "config.toml"


def _toml_str(value: str) -> str:
    if "'" not in value and "\n" not in value and "\r" not in value:
        return f"'{value}'"
    escaped = (value.replace("\\", "\\\\").replace('"', '\\"')
               .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t"))
    return f'"{escaped}"'


def _toml_key(key: str) -> str:
    return key if _BARE_KEY.match(key) else _toml_str(key)


def render_codex_block(entry: dict) -> str:
    args = ", ".join(_toml_str(a) for a in entry["args"])
    env = ", ".join(f"{_toml_key(k)} = {_toml_str(v)}" for k, v in entry["env"].items())
    return "\n".join([
        CODEX_MARKER,
        f"[mcp_servers.{SERVER_NAME}]",
        f"command = {_toml_str(entry['command'])}",
        f"args = [{args}]",
        f"env = {{ {env} }}",
    ]) + "\n"


def _read_codex(path: Path) -> tuple[str | None, dict | None, str]:
    """(text, document, refusal). Text None: no file."""
    if path.is_symlink():
        return None, None, _symlink_refusal(CODEX_LABEL)
    if not path.exists():
        return None, {}, ""
    try:
        text = _text(path.read_bytes())
        return text, tomllib.loads(text), ""
    except OSError as e:
        return None, None, _unreadable(CODEX_LABEL, e)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        return None, None, REFUSE_BAD_TOML


def _codex_entries(doc: dict) -> list[tuple[str, object]]:
    servers = doc.get("mcp_servers") or {}
    return [(name, servers[name]) for name in ALL_SERVER_NAMES
            if isinstance(servers, dict) and name in servers]


def _our_blocks(text: str) -> list[tuple[int, int]]:
    """Every marked block (line range), including one under the old name."""
    lines = text.splitlines(keepends=True)
    found = []
    i = 0
    while i < len(lines):
        if (_OUR_HEADER.match(lines[i]) and i > 0
                and lines[i - 1].rstrip("\r\n") in _CODEX_MARKERS):
            end = i + 1
            while end < len(lines) and not _HEADER.match(lines[end]):
                end += 1
            while end > i + 1 and (not lines[end - 1].strip()
                                   or lines[end - 1].lstrip().startswith("#")):
                end -= 1
            found.append((i - 1, end))
            i = end
        else:
            i += 1
    return found


def _our_block(text: str) -> tuple[int, int] | None:
    """The first marked block, or None."""
    blocks = _our_blocks(text)
    return blocks[0] if blocks else None


def plan_codex(*, env: Mapping[str, str], home: Path) -> PlannedChange:
    path = _codex_path(env, home)
    text, doc, refusal = _read_codex(path)
    if refusal:
        return PlannedChange("codex", "refuse", path, "", refusal)
    entries = _codex_entries(doc or {})
    current = _current(entries)
    if _foreign(entries):
        return PlannedChange("codex", "refuse", path, "", REFUSE_FOREIGN_CODEX)
    if (len(entries) == 1 and entries[0][0] == SERVER_NAME and current is not None
            and current == server_entry()):
        return PlannedChange("codex", "none", path, "")
    new = _prefixed("+", render_codex_block(server_entry()))
    if not entries:
        return PlannedChange("codex", "add", path, "\n".join(new))
    blocks = _our_blocks(text or "")
    if not blocks:
        return PlannedChange("codex", "refuse", path, "", REFUSE_FOREIGN_CODEX)
    old = "".join("".join(text.splitlines(keepends=True)[a:b]) for a, b in blocks)
    return PlannedChange("codex", "replace", path, "\n".join(_prefixed("-", old) + new),
                         old_json=json.dumps(current))


def plan_uninstall_codex(*, env: Mapping[str, str], home: Path) -> PlannedChange:
    path = _codex_path(env, home)
    text, doc, refusal = _read_codex(path)
    if refusal:
        return PlannedChange("codex", "refuse", path, "", refusal)
    entries = _codex_entries(doc or {})
    current = _current(entries)
    if current is None:
        return PlannedChange("codex", "none", path, "",
                             "Inroad isn't set up for Codex; nothing to remove.")
    if _foreign(entries):
        return PlannedChange("codex", "refuse", path, "", REFUSE_FOREIGN_CODEX)
    blocks = _our_blocks(text or "")
    if not blocks:
        return PlannedChange("codex", "refuse", path, "", REFUSE_FOREIGN_CODEX)
    old = "".join("".join(text.splitlines(keepends=True)[a:b]) for a, b in blocks)
    return PlannedChange("codex", "remove", path, "\n".join(_prefixed("-", old)),
                         old_json=json.dumps(current))


def _codex_block_name(text: str, start: int) -> str:
    lines = text.splitlines()
    if start + 1 >= len(lines):
        return ""
    match = _OUR_HEADER.match(lines[start + 1])
    return match.group(1).strip("'\"") if match else ""


def _codex_new_text(action: str, text: str) -> str:
    blocks = _our_blocks(text)
    lines = text.splitlines(keepends=True)
    if action == "remove":
        for start, end in reversed(blocks):
            if start > 0 and not lines[start - 1].strip():
                start -= 1                             # the blank line the add put there
            lines[start:end] = []
        return "".join(lines)
    new_block = render_codex_block(server_entry())
    if not blocks:
        out = text
        if out and not out.endswith("\n"):
            out += "\n"
        return out + ("\n" if out else "") + new_block
    # Replace a block in place, preferring the one under the new name; a
    # pre-rename block is replaced where it is and any duplicates are dropped.
    chosen = next((block for block in blocks
                   if _codex_block_name(text, block[0]) == SERVER_NAME), blocks[0])
    out, last = [], 0
    for start, end in blocks:
        out.extend(lines[last:start])
        if (start, end) == chosen:
            out.append(new_block)
        last = end
    out.extend(lines[last:])
    return "".join(out)


def _codex_parts(text: str) -> tuple[dict, object]:
    doc = tomllib.loads(text) if text else {}
    servers = dict(doc.get("mcp_servers") or {})
    ours = _current([(name, servers[name]) for name in ALL_SERVER_NAMES
                     if name in servers])
    for name in ALL_SERVER_NAMES:
        servers.pop(name, None)
    rest = {k: v for k, v in doc.items() if k != "mcp_servers"}
    if servers:
        rest["mcp_servers"] = servers
    return rest, ours


# ── OpenCode ──
#
# OpenCode keeps one config file per folder: ~/.config/opencode/opencode.json
# (or .jsonc), moved by OPENCODE_CONFIG_DIR / XDG_CONFIG_HOME. V2 nests MCP
# servers under "mcp.servers"; V1 put them straight under "mcp". Both work
# here: the shape already in the file wins, then the installed CLI's major
# version, then V2.
#
# JSONC is normal there (comments, trailing commas), and json.dumps would
# delete them. So the file is edited by splicing text: only our member is
# inserted, replaced or removed, and the result is checked by parsing the
# document with comments ignored. Anything ambiguous is refused.

OPENCODE_LABEL = "~/.config/opencode/opencode.json"
REFUSE_NO_OPENCODE = ("OpenCode isn't installed here (no `opencode` command and no "
                      "~/.config/opencode folder).")
REFUSE_BAD_OPENCODE = "OpenCode's config isn't valid JSON/JSONC, so it was left alone."
REFUSE_FOREIGN_OPENCODE = ("OpenCode's config already has a Inroad server that this "
                           "command didn't add. Edit it yourself, or remove it and run this again.")
RESTART_OPENCODE = "Restart OpenCode (or run `opencode reload`) to pick it up."
OPENCODE_FILES = ("opencode.json", "opencode.jsonc")


def opencode_config_dir(*, env: Mapping[str, str], home: Path) -> Path:
    if env.get("OPENCODE_CONFIG_DIR"):
        return Path(env["OPENCODE_CONFIG_DIR"])
    base = env.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path(home) / ".config") / "opencode"


def opencode_config_path(*, env: Mapping[str, str], home: Path) -> Path:
    """The file OpenCode reads here: the one that exists, else opencode.json."""
    folder = opencode_config_dir(env=env, home=home)
    for name in OPENCODE_FILES:
        if (folder / name).is_file():
            return folder / name
    return folder / "opencode.json"


def opencode_entry(schema: str = "v2") -> dict:
    entry = {"type": "local",
             "command": [sys.executable, "-P", "-m", "inroad", "mcp"],
             "environment": {HOME_ENV: str(PROJECT_ROOT)}}
    if schema == "v1":
        entry["enabled"] = True
    return entry


def _is_ours_opencode(entry) -> bool:
    """`command` is the whole argv here, not command + args."""
    if not isinstance(entry, dict):
        return False
    command = entry.get("command")
    if not isinstance(command, list) or not command:
        return False
    head = str(command[0]).replace("\\", "/").rsplit("/", 1)[-1].lower()
    args = [str(a) for a in command[1:]]
    if args[-3:] in (["-m", "inroad", "mcp"], ["-m", "sellbird", "mcp"]):
        return True
    return head.removesuffix(".exe") in ALL_SERVER_NAMES and args == ["mcp"]


def _same_opencode(entry, schema: str) -> bool:
    """Equal to ours. `enabled` (V1) and `disabled` are defaults, not meaning."""
    if not isinstance(entry, dict):
        return False

    def plain(value):
        return {k: v for k, v in value.items() if k not in ("enabled", "disabled")}

    return plain(entry) == plain(opencode_entry(schema))


# JSONC reading

def _jsonc_to_json(text: str) -> str:
    """Comments blanked out and a trailing comma dropped, so json.loads can
    read a JSONC document. For reading only: the file is never written with it."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == '"':
                    j += 1
                    break
                j += 1
            out.append(text[i:j])
            i = j
        elif text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j == -1 else j
            out.append(" " * (j - i))
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            out.append("".join(ch if ch in "\r\n" else " " for ch in text[i:j]))
            i = j
        else:
            out.append(c)
            i += 1
    cleaned = "".join(out)
    out, i, n = [], 0, len(cleaned)
    while i < n:
        c = cleaned[i]
        if c == '"':
            j = i + 1
            while j < n:
                if cleaned[j] == "\\":
                    j += 2
                    continue
                if cleaned[j] == '"':
                    j += 1
                    break
                j += 1
            out.append(cleaned[i:j])
            i = j
        elif c == ",":
            j = i + 1
            while j < n and cleaned[j] in " \t\r\n":
                j += 1
            out.append(" " if j < n and cleaned[j] in "}]" else c)
            i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _read_opencode(path: Path) -> tuple[str, dict, str]:
    """(text as it is on disk, document, refusal). A missing file is empty."""
    if path.is_symlink():
        return "", {}, _symlink_refusal(OPENCODE_LABEL)
    if not path.exists():
        return "", {}, ""
    try:
        text = _text(path.read_bytes())
    except OSError as e:
        return "", {}, _unreadable(OPENCODE_LABEL, e)
    try:
        doc = json.loads(_jsonc_to_json(text))
    except (ValueError, UnicodeDecodeError):
        return text, {}, REFUSE_BAD_OPENCODE
    if not isinstance(doc, dict):
        return text, {}, REFUSE_BAD_OPENCODE
    return text, doc, ""


def _opencode_schema(doc: dict) -> str:
    """The shape this file already uses, or "" when it says nothing."""
    mcp = doc.get("mcp")
    if not isinstance(mcp, dict):
        return ""
    if isinstance(mcp.get("servers"), dict):
        return "v2"
    for key, value in mcp.items():
        if key in ("servers", "timeout", "timeouts"):
            continue
        if isinstance(value, dict) and {"type", "command", "url"} & set(value):
            return "v1"
    return ""


def _opencode_major(which=shutil.which, runner=subprocess.run) -> int | None:
    """The installed CLI's major version (2 = mcp.servers, 1 = mcp.<name>)."""
    exe = which("opencode")
    if not exe:
        return None
    try:
        result = runner([exe, "--version"], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if getattr(result, "returncode", 1) != 0:
        return None
    match = re.search(r"(\d+)\.\d+", str(getattr(result, "stdout", "") or ""))
    return int(match.group(1)) if match else None


def _opencode_entries(doc: dict) -> list[tuple[str, object]]:
    """(name, entry) wherever this file keeps servers, new name first."""
    mcp = doc.get("mcp")
    if not isinstance(mcp, dict):
        return []
    out = []
    servers = mcp.get("servers")
    if isinstance(servers, dict):
        out += [(name, servers[name]) for name in ALL_SERVER_NAMES if name in servers]
    out += [(name, mcp[name]) for name in ALL_SERVER_NAMES if name in mcp]
    return out


def _opencode_current(doc: dict) -> object:
    """Our entry wherever this file keeps servers, or None."""
    return _current(_opencode_entries(doc))


def _opencode_paths() -> tuple[tuple[str, ...], ...]:
    return tuple((prefix + (name,))
                 for name in ALL_SERVER_NAMES
                 for prefix in (("mcp", "servers"), ("mcp",)))


def _opencode_preview(old, new) -> str:
    lines = []
    if old is not None:
        lines += _prefixed("-", json.dumps({SERVER_NAME: old}, indent=2))
    if new is not None:
        lines += _prefixed("+", json.dumps({SERVER_NAME: new}, indent=2))
    return "\n".join(lines)


def _opencode_detected(which, env: Mapping[str, str], home: Path) -> bool:
    return bool(which("opencode")) or opencode_config_dir(env=env, home=home).is_dir()


def plan_opencode(*, env: Mapping[str, str], home: Path, which=shutil.which,
                  runner=subprocess.run) -> PlannedChange:
    folder = opencode_config_dir(env=env, home=home)
    path = opencode_config_path(env=env, home=home)
    if not which("opencode") and not folder.is_dir():
        return PlannedChange("opencode", "refuse", None, "", REFUSE_NO_OPENCODE)
    text, doc, refusal = _read_opencode(path)
    if refusal:
        return PlannedChange("opencode", "refuse", path, "", refusal)
    schema = _opencode_schema(doc)
    if not schema:
        major = _opencode_major(which, runner)
        schema = "v2" if major in (None, 2) else "v1"
    entries = _opencode_entries(doc)
    current = _current(entries)
    if any(not _is_ours_opencode(entry) for _, entry in entries):
        return PlannedChange("opencode", "refuse", path, "", REFUSE_FOREIGN_OPENCODE)
    if (len(entries) == 1 and entries[0][0] == SERVER_NAME and current is not None
            and _same_opencode(current, schema)):
        return PlannedChange("opencode", "none", path, "", schema=schema)
    return PlannedChange(
        "opencode", "add" if not entries else "replace", path,
        _opencode_preview(current, opencode_entry(schema)), schema=schema,
        old_json=json.dumps(current) if current is not None else "")


def plan_uninstall_opencode(*, env: Mapping[str, str], home: Path,
                            which=shutil.which, runner=subprocess.run) -> PlannedChange:
    folder = opencode_config_dir(env=env, home=home)
    path = opencode_config_path(env=env, home=home)
    if not which("opencode") and not folder.is_dir():
        return PlannedChange("opencode", "refuse", None, "", REFUSE_NO_OPENCODE)
    text, doc, refusal = _read_opencode(path)
    if refusal:
        return PlannedChange("opencode", "refuse", path, "", refusal)
    entries = _opencode_entries(doc)
    current = _current(entries)
    schema = _opencode_schema(doc) or "v2"
    if current is None:
        return PlannedChange("opencode", "none", path, "", schema=schema,
                             reason="Inroad isn't set up for OpenCode; nothing to remove.")
    if any(not _is_ours_opencode(entry) for _, entry in entries):
        return PlannedChange("opencode", "refuse", path, "", REFUSE_FOREIGN_OPENCODE)
    return PlannedChange("opencode", "remove", path,
                         _opencode_preview(current, None), schema=schema,
                         old_json=json.dumps(current))


# OpenCode's config is JSONC, so the only safe edit is a text splice: find the
# object, find our member, change just that span. These helpers tokenize the
# document (strings and comments understood) and never re-serialize it.

@dataclass
class _Tok:
    kind: str          # "{", "}", "[", "]", ",", ":", "str", "lit"
    start: int
    end: int
    value: str = ""


@dataclass
class _Member:
    key: str
    key_start: int
    value_start: int
    value_end: int
    value_index: int
    comma_start: int | None
    prev_end: int      # end of the "{", or of the previous member's comma


def _tokens(text: str) -> list[_Tok]:
    found, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j == -1 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j == -1 else j + 2
        elif c == '"':
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == '"':
                    break
                j += 1
            found.append(_Tok("str", i, j + 1, text[i + 1:j]))
            i = j + 1
        elif c in "{}[],:":
            found.append(_Tok(c, i, i + 1))
            i += 1
        else:
            j = i
            while j < n and text[j] not in ' \t\r\n,]}':
                j += 1
            found.append(_Tok("lit", i, j, text[i:j]))
            i = j
    return found


def _skip_value(tokens: list[_Tok], i: int) -> int:
    if tokens[i].kind in ("{", "["):
        depth = 0
        while i < len(tokens):
            kind = tokens[i].kind
            if kind in ("{", "["):
                depth += 1
            elif kind in ("}", "]"):
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        raise ValueError("unclosed value")
    return i + 1


def _object_members(tokens: list[_Tok], open_index: int) -> tuple[list[_Member], int]:
    if tokens[open_index].kind != "{":
        raise ValueError("not an object")
    i, prev_end = open_index + 1, tokens[open_index].end
    members: list[_Member] = []
    while i < len(tokens):
        if tokens[i].kind == "}":
            return members, i
        if tokens[i].kind == ",":
            i += 1
            continue
        if tokens[i].kind != "str":
            raise ValueError("expected a key")
        key = tokens[i]
        i += 1
        if i >= len(tokens) or tokens[i].kind != ":":
            raise ValueError("expected a colon")
        i += 1
        value_index = i
        value_start = tokens[i].start
        i = _skip_value(tokens, i)
        value_end = tokens[i - 1].end
        comma_start = None
        comma_end = value_end
        if i < len(tokens) and tokens[i].kind == ",":
            comma_start, comma_end = tokens[i].start, tokens[i].end
            i += 1
        members.append(_Member(key.value, key.start, value_start, value_end,
                               value_index, comma_start, prev_end))
        prev_end = comma_end
    raise ValueError("unclosed object")


def _single_member(members: list[_Member], key: str) -> _Member | None:
    found = [m for m in members if m.key == key]
    if len(found) > 1:
        raise InstallError(REFUSE_BAD_OPENCODE)       # duplicate keys: don't guess
    return found[0] if found else None


def _line_indent(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    i = start
    while i < len(text) and text[i] in " \t":
        i += 1
    return text[start:i]


def _indent_unit(text: str) -> str:
    widths = [len(line) - len(line.lstrip(" ")) for line in text.splitlines()
              if line.startswith(" ") and line.lstrip(" ")]
    if not widths:
        return "  "
    smallest = min(widths)
    return " " * (smallest if smallest in (2, 4, 8) else 2)


def _render_value(value, indent: str, unit: str) -> str:
    """JSON for `value`, indented to sit after a key at `indent`. Lists of
    plain values stay on one line, the way OpenCode's own docs write them."""
    def render(item, at: str) -> str:
        if isinstance(item, dict) and item:
            rows = ["{"]
            entries = list(item.items())
            for i, (key, inner) in enumerate(entries):
                comma = "," if i < len(entries) - 1 else ""
                rows.append(f"{at}{unit}{json.dumps(key)}: {render(inner, at + unit)}{comma}")
            rows.append(at + "}")
            return "\n".join(rows)
        if isinstance(item, list) and item and all(
                not isinstance(inner, (dict, list)) for inner in item):
            return "[" + ", ".join(json.dumps(inner, ensure_ascii=False)
                                   for inner in item) + "]"
        if isinstance(item, list) and item:
            rows = ["["]
            for i, inner in enumerate(item):
                comma = "," if i < len(item) - 1 else ""
                rows.append(f"{at}{unit}{render(inner, at + unit)}{comma}")
            rows.append(at + "]")
            return "\n".join(rows)
        return json.dumps(item, ensure_ascii=False)
    return render(value, indent)


def _object_index(tokens: list[_Tok], path: tuple[str, ...]) -> int:
    index = 0
    for key in path:
        members, _ = _object_members(tokens, index)
        member = _single_member(members, key)
        if member is None:
            raise ValueError("missing object")
        if tokens[member.value_index].kind != "{":
            raise InstallError(REFUSE_BAD_OPENCODE)   # a key we need isn't an object
        index = member.value_index
    return index


def _nest(path: tuple[str, ...], value):
    for key in reversed(path):
        value = {key: value}
    return value


def _insert_at(text: str, path: tuple[str, ...], value) -> str:
    """Insert value at the JSON path, creating any missing object on the way."""
    for depth in range(len(path) - 1, 0, -1):
        tokens = _tokens(text)
        try:
            obj = _object_index(tokens, path[:depth])
        except ValueError:
            continue                       # that parent isn't there: go shallower
        return _insert_member(text, tokens, obj, path[depth],
                              _nest(path[depth + 1:], value), _indent_unit(text))
    tokens = _tokens(text)
    return _insert_member(text, tokens, _object_index(tokens, ()), path[0],
                          _nest(path[1:], value), _indent_unit(text))


def _insert_member(text: str, tokens: list[_Tok], obj_index: int, key: str,
                   value, unit: str) -> str:
    members, close_index = _object_members(tokens, obj_index)
    open_tok, close_tok = tokens[obj_index], tokens[close_index]
    newline = "\r\n" if "\r\n" in text else "\n"
    outer = _line_indent(text, open_tok.start)
    inner = text[open_tok.end:close_tok.start]
    if inner.strip():
        indent = _line_indent(text, members[0].key_start)
        rendered = _render_value(value, indent, unit)
        rest = inner
        if rest[:1] not in ("\r", "\n"):
            rest = newline + indent + rest.lstrip(" \t")
        return (text[:open_tok.end] + newline + indent + f'"{key}": ' + rendered
                + "," + rest + text[close_tok.start:])
    indent = outer + unit
    rendered = _render_value(value, indent, unit)
    return (text[:open_tok.end] + newline + indent + f'"{key}": ' + rendered
            + newline + outer + text[close_tok.start:])


def _remove_at(text: str, path: tuple[str, ...]) -> str:
    tokens = _tokens(text)
    obj = _object_index(tokens, path[:-1])
    members, _ = _object_members(tokens, obj)
    member = _single_member(members, path[-1])
    if member is None:
        return text
    position = members.index(member)
    if member.comma_start is not None:
        return text[:member.prev_end] + text[member.comma_start + 1:]
    previous = members[position - 1] if position else None
    start = (previous.comma_start if previous and previous.comma_start is not None
             else member.prev_end)
    return text[:start] + text[member.value_end:]


def _replace_at(text: str, path: tuple[str, ...], value) -> str:
    tokens = _tokens(text)
    obj = _object_index(tokens, path[:-1])
    members, _ = _object_members(tokens, obj)
    member = _single_member(members, path[-1])
    if member is None:
        return text
    indent = _line_indent(text, member.key_start)
    return (text[:member.value_start] + _render_value(value, indent, _indent_unit(text))
            + text[member.value_end:])


def _opencode_new_text(action: str, text: str, schema: str) -> str:
    if not text.strip():
        text = "{}"
    doc = json.loads(_jsonc_to_json(text))
    if not isinstance(doc, dict):
        raise InstallError(REFUSE_BAD_OPENCODE)
    mcp = doc.get("mcp")
    if mcp is not None and not isinstance(mcp, dict):
        raise InstallError(REFUSE_BAD_OPENCODE)
    if isinstance(mcp, dict):
        servers = mcp.get("servers")
        if servers is not None and not isinstance(servers, dict):
            raise InstallError(REFUSE_BAD_OPENCODE)
    try:
        # Drop any entry under the new or an old name; then add the new one.
        for path in _opencode_paths():
            try:
                text = _remove_at(text, path)
            except ValueError:
                continue
        if action == "remove":
            return text
        key = ("mcp", "servers", SERVER_NAME) if schema == "v2" else ("mcp", SERVER_NAME)
        return _insert_at(text, key, opencode_entry(schema))
    except (ValueError, IndexError, KeyError) as e:
        raise InstallError(REFUSE_BAD_OPENCODE) from e


def _opencode_parts(text: str) -> tuple[dict, object]:
    """(the document without our entry, our entry or None), for verification."""
    doc = json.loads(_jsonc_to_json(text)) if text.strip() else {}
    mcp = doc.get("mcp")
    ours = _current(_opencode_entries(doc))
    if isinstance(mcp, dict):
        servers = mcp.get("servers")
        if isinstance(servers, dict):
            for name in ALL_SERVER_NAMES:
                servers.pop(name, None)
            if not servers:
                mcp.pop("servers", None)
        for name in ALL_SERVER_NAMES:
            mcp.pop(name, None)
        if mcp:
            doc["mcp"] = mcp
        else:
            doc.pop("mcp", None)
    return doc, ours


# ── Applying ──

BOM = "\ufeff"
LOCKED = ("{label} is open in another app that won't let it be changed. Close that app "
          "(or quit the agent) and try again. Nothing was changed.")


def _text(data: bytes) -> str:
    """UTF-8, with a byte-order mark (Windows Notepad adds one) set aside."""
    return data.decode("utf-8").removeprefix(BOM)


def _same_style(new: str, original: str) -> str:
    """Keep the file's own line endings (CRLF on Windows) and its mark."""
    if "\r\n" in original:
        new = new.replace("\r\n", "\n").replace("\n", "\r\n")
    return (BOM + new) if original.startswith(BOM) else new


def _backup_path(path: Path, now: datetime) -> Path:
    """A fresh name: two changes in one second must not overwrite a backup."""
    base = f"{path.name}.inroad-backup-{now:%Y%m%d%H%M%S}"
    candidate, n = path.with_name(base), 2
    while candidate.exists():
        candidate, n = path.with_name(f"{base}-{n}"), n + 1
    return candidate


def _write_atomic(target: Path, text: str) -> None:
    """Temp file in the same folder, then os.replace: never a half-written file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
        if target.exists():
            shutil.copymode(target, tmp)               # ~/.claude.json is private
        _replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class FileLocked(InstallError):
    """Another app holds the file (Windows): nothing was written."""


def _replace(tmp: str, target: Path, tries: int = 5, wait: float = 0.2) -> None:
    """os.replace, a few times: on Windows an app reading the file at that
    moment makes it fail with PermissionError."""
    import time
    for attempt in range(tries):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            if attempt == tries - 1:
                raise FileLocked(LOCKED.format(label=target.name))
            time.sleep(wait)


def _write_private(path: Path, data: bytes, *, exclusive: bool) -> None:
    """Write `data` to a file created owner-only (0o600) whatever the umask, so
    a config's contents never sit in a world-readable file, even briefly."""
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0)
    flags |= os.O_EXCL if exclusive else os.O_TRUNC
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _restore(data: bytes, backup: Path, target: Path) -> None:
    """Put the original bytes back, atomically, by its own path (not the writer)."""
    tmp = target.with_name(f".{target.name}.restore.tmp")
    try:
        tmp.unlink(missing_ok=True)                    # a leftover from a crash
        _write_private(tmp, data, exclusive=True)
        shutil.copymode(backup, tmp)                   # then the original's own mode
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _label(change: PlannedChange) -> str:
    return {"claude": CLAUDE_LABEL, "claude_desktop": DESKTOP_LABEL,
            "opencode": OPENCODE_LABEL}.get(change.client, CODEX_LABEL)


def _cant_back_up(label: str, e: OSError) -> InstallError:
    return InstallError(f"{label} couldn't be read or backed up "
                        f"({e.strerror or type(e).__name__}), so nothing was changed.")


def _read(change: PlannedChange) -> bytes | None:
    """The file's bytes (None when it doesn't exist); a symlink is refused."""
    path, label = change.path, _label(change)
    if path.is_symlink():
        raise InstallError(_symlink_refusal(label))
    try:
        return path.read_bytes() if path.exists() else None
    except OSError as e:
        raise _cant_back_up(label, e)


def _back_up(change: PlannedChange, data: bytes | None, now: datetime) -> Path | None:
    """A backup of exactly these bytes, created owner-only, then given the
    original's mode (~/.claude.json is private)."""
    if data is None:
        return None
    path = change.path
    try:
        backup = _backup_path(path, now)
        _write_private(backup, data, exclusive=True)
        shutil.copymode(path, backup)
        return backup
    except OSError as e:
        raise _cant_back_up(_label(change), e)


def _read_and_back_up(change: PlannedChange, now: datetime) -> tuple[bytes | None, Path | None]:
    """The file's bytes and its backup, taken from those same bytes."""
    data = _read(change)
    return data, _back_up(change, data, now)


def _apply_file(change: PlannedChange, now: datetime) -> None:
    path = change.path
    data = _read(change)
    existed = data is not None
    try:
        raw = data.decode("utf-8") if existed else ""
        original = raw.removeprefix(BOM)
        if change.client == "claude":
            new_text, parts = _claude_new_text(change.action, original), _claude_parts
        elif change.client == "claude_desktop":
            new_text = _claude_new_text(change.action, original, REFUSE_FOREIGN_DESKTOP)
            parts = _claude_parts
        elif change.client == "opencode":
            new_text = _opencode_new_text(change.action, original, change.schema)
            parts = _opencode_parts
        else:
            new_text, parts = _codex_new_text(change.action, original), _codex_parts
    except (ValueError, UnicodeDecodeError):           # changed since the preview
        bad = {"claude": REFUSE_BAD_JSON, "claude_desktop": REFUSE_BAD_DESKTOP_JSON,
               "opencode": REFUSE_BAD_OPENCODE}.get(change.client, REFUSE_BAD_TOML)
        raise InstallError(bad)
    backup = _back_up(change, data, now)               # only once it parsed: no stray backup
    try:
        _write_atomic(path, _same_style(new_text, raw))
        rest_after, ours_after = parts(_text(path.read_bytes()))
        rest_before, _ = parts(original)
        wanted = None if change.action == "remove" else (
            opencode_entry(change.schema) if change.client == "opencode" else server_entry())
        ok = rest_after == rest_before and ours_after == wanted
    except FileLocked:
        raise                                          # the original is untouched
    except Exception:
        ok = False
    if not ok:
        if existed:
            _restore(data, backup, path)
        else:
            path.unlink(missing_ok=True)
        raise InstallVerifyFailed(VERIFY_FAILED)


def _run_cli(argv: tuple[str, ...], runner) -> None:
    try:
        result = runner(list(argv), capture_output=True, text=True, encoding="utf-8",
                        errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise InstallError(f"`{shlex.join(argv[:3])}` couldn't run ({type(e).__name__})")
    if result.returncode != 0:
        detail = ((result.stderr or result.stdout or "").strip().splitlines() or [""])[-1]
        raise InstallError(f"`{shlex.join(argv[:3])}` failed: {detail}".rstrip(": "))


def _kept_at(backup: Path | None) -> str:
    return f" Your previous file is at {backup}." if backup else ""


def _apply_cli(change: PlannedChange, runner, now: datetime, *, expect_absent: bool) -> None:
    """Run `claude mcp …`, roll back a half-done replace, then check the file."""
    _, backup = _read_and_back_up(change, now)
    if change.pre_argv:
        _run_cli(change.pre_argv, runner)
    try:
        _run_cli(change.argv, runner)
    except InstallError as add_failed:
        if not change.pre_argv:
            raise
        # The old entry is gone and the new one didn't go in: put the old one back.
        try:
            _run_cli(_claude_cli_argv(change.argv[0], "add", json.loads(change.old_json)),
                     runner)
        except InstallError:
            raise InstallError("The old Inroad entry was removed and the new one "
                               f"couldn't be added ({add_failed})." + _kept_at(backup))
        raise InstallError(f"{add_failed}. Your previous Inroad entry was put back.")
    doc, refusal = _read_claude(change.path)
    entry = (doc or {}).get("mcpServers", {}).get(SERVER_NAME)
    # An unreadable file afterwards proves nothing, even for a remove.
    if refusal or not (entry is None if expect_absent else _same(entry)):
        raise InstallError("Claude Code's config didn't end up as expected after "
                           "`claude mcp`." + _kept_at(backup))


def apply_change(change: PlannedChange, *, runner=subprocess.run, now: datetime) -> str:
    """Make the planned change and say what happened."""
    name = CLIENT_NAMES[change.client]
    if change.action == "refuse":
        return change.reason
    if change.action == "none":
        return change.reason or f"Already set up for {name}."
    removing = change.action == "remove" or (change.argv[2:3] == ("remove",))
    done = (f"Removed Inroad from {name}." if removing
            else f"Added Inroad to {name}.")
    if change.action == "cli":
        _apply_cli(change, runner, now, expect_absent=removing)
        return f"{done} Start a new Claude Code session to use it."
    _apply_file(change, now)
    if change.client == "claude":
        return f"{done} {RESTART_CLAUDE}"
    if change.client == "claude_desktop":
        return f"{done} {RESTART_DESKTOP}"
    if change.client == "opencode":
        return f"{done} {RESTART_OPENCODE}"
    return f"{done} Restart Codex to pick it up."


def print_config() -> str:
    """Everything needed to add the server by hand. Writes nothing."""
    entry = server_entry()
    opencode = {"mcp": {"servers": {SERVER_NAME: opencode_entry("v2")}}}
    return "\n\n".join([
        json.dumps({"mcpServers": {SERVER_NAME: entry}}, indent=2),
        render_codex_block(entry).rstrip("\n"),
        json.dumps(opencode, indent=2),
        (f"Any other MCP client: command {entry['command']}, args -P -m inroad mcp, "
         f"env {HOME_ENV}={entry['env'][HOME_ENV]}"),
    ])


# ── The command ──

def _codex_detected(which, env: Mapping[str, str], home: Path) -> bool:
    return bool(which("codex")) or _codex_path(env, home).parent.is_dir()


def run_command(action: str, client: str | None, *, print_only: bool = False,
                yes: bool = False, home: Path | None = None,
                env: Mapping[str, str] | None = None, which=shutil.which,
                runner=subprocess.run, isatty: Callable[[], bool] | None = None,
                ask: Callable[[str], str] = input, out: Callable[[str], None] = print,
                now: datetime | None = None) -> int:
    """`inroad mcp install|uninstall [claude|codex|opencode]`. Returns the exit code.

    With no client only Claude Code is touched; Codex and OpenCode need
    spelling out, and each gets a one-line hint when it's installed.
    """
    try:
        require_self_hosted("mcp_install")  # a server has no coding agent to add
    except NotOnHosted as e:
        out(e.payload["message"])
        return 1
    if print_only:
        out(print_config())
        return 0
    home = Path.home() if home is None else Path(home)
    env = os.environ if env is None else env
    isatty = isatty or sys.stdin.isatty
    target = (client or "claude").replace("-", "_")
    if target == "claude":
        plan = plan_claude if action == "install" else plan_uninstall_claude
        change = plan(home=home, which=which, runner=runner)
    elif target == "claude_desktop":
        plan = plan_claude_desktop if action == "install" else plan_uninstall_claude_desktop
        change = plan(env=env, home=home)
    elif target == "opencode":
        plan = plan_opencode if action == "install" else plan_uninstall_opencode
        change = plan(env=env, home=home, which=which, runner=runner)
    else:
        plan = plan_codex if action == "install" else plan_uninstall_codex
        change = plan(env=env, home=home)

    hints = []
    if client is None:
        verb = "add Inroad to it too" if action == "install" else \
            "remove Inroad from it too"
        if _codex_detected(which, env, home):
            hints.append(f"Codex found. To {verb}, run: inroad mcp {action} codex "
                         "(or inroad connect for every agent here)")
        if _opencode_detected(which, env, home):
            hints.append(f"OpenCode found. To {verb}, run: inroad mcp {action} opencode "
                         "(or inroad connect for every agent here)")

    code = _show_and_apply(change, yes=yes, isatty=isatty, ask=ask, out=out,
                           runner=runner, now=now or datetime.now())
    for hint in hints:
        out(hint)
    return code


def _show_and_apply(change: PlannedChange, *, yes, isatty, ask, out, runner, now) -> int:
    name = CLIENT_NAMES[change.client]
    if change.action == "refuse":
        out(change.reason)
        return 1
    if change.action == "none":
        out(apply_change(change, runner=runner, now=now))
        return 0
    if change.action == "cli":
        out(f"{name}: this will run")
    else:
        out(f"{name}: {change.path}")
    out(change.preview)
    if not yes:
        if not isatty():
            out(NOT_TTY)
            return 2
        if ask("Apply this change? [y/N] ").strip().lower() not in ("y", "yes"):
            out("Nothing was changed.")
            return 1
    try:
        out(apply_change(change, runner=runner, now=now))
    except InstallError as e:
        out(str(e))
        return 1
    return 0
