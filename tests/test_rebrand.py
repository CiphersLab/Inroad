"""The rename: old homes, configs, env vars and MCP entries keep working."""

import json
import sys
import tomllib
from datetime import datetime
from types import SimpleNamespace

import pytest

import inroad.config as config
import inroad.mcp_install as mi
import inroad.paths as paths
import inroad.workspace_home as workspace_home
from inroad import legacy

NOW = datetime(2026, 12, 12, 9, 0, 0)


# â”€â”€ home folder and settings â”€â”€

def test_home_env_accepts_the_new_and_old_names(tmp_path):
    def resolve(**env):
        return paths.resolve_home(env=env, package_root=tmp_path,
                                  platform="linux", home=tmp_path)

    assert resolve(INROAD_HOME=str(tmp_path / "new")) == (tmp_path / "new").resolve()
    assert resolve(SELLBIRD_HOME=str(tmp_path / "old")) == (tmp_path / "old").resolve()
    assert resolve(HARVEY_HOME=str(tmp_path / "older")) == (tmp_path / "older").resolve()


def test_an_existing_old_user_folder_is_used_in_place(tmp_path):
    old = paths.user_home_default("linux", {}, tmp_path, app_dir="sellbird")
    old.mkdir(parents=True)
    assert paths.resolve_home(env={}, package_root=tmp_path, platform="linux",
                              home=tmp_path) == old


def test_old_config_names_are_read(tmp_path, monkeypatch):
    (tmp_path / "sellbird.yaml").write_text("persona: {}\n", encoding="utf-8")
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(workspace_home, "current_home",
                        lambda: SimpleNamespace(config_file=None))
    monkeypatch.chdir(tmp_path)
    assert config._find_config_file() == str(tmp_path / "sellbird.yaml")


def test_the_new_local_config_wins_over_the_old_one(tmp_path, monkeypatch):
    (tmp_path / "sellbird.local.yaml").write_text("persona: {}\n", encoding="utf-8")
    (tmp_path / "inroad.local.yaml").write_text("persona: {}\n", encoding="utf-8")
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(workspace_home, "current_home",
                        lambda: SimpleNamespace(config_file=None))
    monkeypatch.chdir(tmp_path)
    assert config._find_config_file() == str(tmp_path / "inroad.local.yaml")


def test_old_settings_fill_in_unset_new_ones():
    env = {"SELLBIRD_UID": "501", "HARVEY_GID": "20", "INROAD_UID": "1000"}
    assert legacy.adopt_legacy_env(env) == ["INROAD_GID"]
    assert env["INROAD_UID"] == "1000" and env["INROAD_GID"] == "20"


# â”€â”€ MCP entries written before the rename â”€â”€

def old_claude_entry():
    return {**mi.server_entry(), "args": ["-P", "-m", "sellbird", "mcp"]}


def test_an_old_claude_entry_is_replaced_not_left_behind(tmp_path):
    path = tmp_path / ".claude.json"
    path.write_text(json.dumps({"mcpServers": {"sellbird": old_claude_entry()}}),
                    encoding="utf-8")
    change = mi.plan_claude(home=tmp_path, which=lambda name: None)
    assert change.action == "replace"
    mi.apply_change(change, now=NOW)
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert set(doc["mcpServers"]) == {"inroad"}
    assert mi.is_ours(doc["mcpServers"]["inroad"])


def test_an_old_codex_block_is_replaced_not_left_behind(tmp_path):
    env = {"CODEX_HOME": str(tmp_path / ".codex")}
    path = tmp_path / ".codex" / "config.toml"
    path.parent.mkdir(parents=True)
    old = mi.render_codex_block(old_claude_entry())
    old = old.replace(mi.CODEX_MARKER, mi.LEGACY_CODEX_MARKERS[0])
    old = old.replace("[mcp_servers.inroad]", "[mcp_servers.sellbird]")
    path.write_text("model = 'm'\n\n" + old, encoding="utf-8")
    change = mi.plan_codex(env=env, home=tmp_path)
    assert change.action == "replace"
    mi.apply_change(change, now=NOW)
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    assert set(doc["mcp_servers"]) == {"inroad"}


def test_an_old_opencode_entry_is_replaced_not_left_behind(tmp_path):
    env = {"OPENCODE_CONFIG_DIR": str(tmp_path / "opencode")}
    path = tmp_path / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True)
    old = mi.opencode_entry("v2")
    old["command"] = [sys.executable, "-P", "-m", "sellbird", "mcp"]
    path.write_text(json.dumps({"mcp": {"servers": {"sellbird": old}}}),
                    encoding="utf-8")
    change = mi.plan_opencode(env=env, home=tmp_path,
                              which=lambda name: "/bin/opencode")
    assert change.action == "replace"
    mi.apply_change(change, now=NOW)
    doc = json.loads(mi._jsonc_to_json(path.read_text(encoding="utf-8")))
    assert set(doc["mcp"]["servers"]) == {"inroad"}


def test_is_ours_recognises_the_old_launch():
    assert mi.is_ours({"command": "/x/python", "args": ["-P", "-m", "sellbird", "mcp"]})
    assert mi.is_ours({"command": "/x/sellbird", "args": ["mcp"]})
    assert not mi.is_ours({"command": "npx", "args": ["sellbird"]})

