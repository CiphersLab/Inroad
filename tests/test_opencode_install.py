"""`sellbird mcp install opencode` and `sellbird connect opencode`.

OpenCode keeps MCP servers in a JSONC file: V2 nests them under
"mcp.servers", V1 kept them straight under "mcp". Every test points
OPENCODE_CONFIG_DIR into tmp_path and uses a fake runner, so nothing here can
touch a real ~/.config/opencode or run the real `opencode`.
"""

import json
from datetime import datetime

import pytest

from sellbird import connect
from sellbird import mcp_install as mi

NOW = datetime(2026, 12, 11, 9, 0, 0)


def no_cli(_name):
    return None


class FakeRunner:
    """Records argv and answers `opencode --version`; runs nothing."""

    def __init__(self, version="2.0.27", returncode=0):
        self.version = version
        self.returncode = returncode
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))

        class Done:
            pass
        Done.returncode = self.returncode
        Done.stdout = self.version
        Done.stderr = ""
        return Done()


def env(tmp_path, **extra):
    return {"OPENCODE_CONFIG_DIR": str(tmp_path / "opencode"), **extra}


def cfg(tmp_path):
    return tmp_path / "opencode" / "opencode.json"


def write(tmp_path, text, name="opencode.json"):
    path = tmp_path / "opencode" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def read(path):
    return path.read_text(encoding="utf-8")


def parse(path):
    return json.loads(mi._jsonc_to_json(read(path).removeprefix("\ufeff")))


def backups(folder):
    return sorted(p.name for p in folder.iterdir() if ".sellbird-backup-" in p.name)


def plan(tmp_path, *, install=True, which=lambda n: "/bin/opencode", runner=None,
         environment=None):
    fn = mi.plan_opencode if install else mi.plan_uninstall_opencode
    return fn(env=environment or env(tmp_path), home=tmp_path, which=which,
              runner=runner or FakeRunner())


# ── V2: mcp.servers ──

def test_v2_file_is_created_in_a_new_folder(tmp_path):
    change = plan(tmp_path)
    assert change.action == "add"
    assert change.schema == "v2"
    assert change.path == cfg(tmp_path)
    assert "+" in change.preview and "sellbird" in change.preview

    message = mi.apply_change(change, now=NOW)
    assert message == f"Added Sellbird to OpenCode. {mi.RESTART_OPENCODE}"
    assert parse(cfg(tmp_path)) == {"mcp": {"servers": {"sellbird": mi.opencode_entry("v2")}}}
    assert backups(tmp_path / "opencode") == []
    # Second time: nothing to do, nothing asked.
    assert plan(tmp_path).action == "none"


def test_v2_keeps_other_servers_and_settings(tmp_path):
    doc = {"$schema": "https://opencode.ai/config.json", "model": "anthropic/claude-sonnet-5-5",
           "mcp": {"servers": {"other": {"type": "local", "command": ["node", "x.js"]}}}}
    path = write(tmp_path, json.dumps(doc, indent=2))
    change = plan(tmp_path)
    assert change.action == "add"
    mi.apply_change(change, now=NOW)
    got = parse(path)
    assert got["model"] == "anthropic/claude-sonnet-5-5"
    assert got["mcp"]["servers"]["other"] == {"type": "local", "command": ["node", "x.js"]}
    assert got["mcp"]["servers"]["sellbird"] == mi.opencode_entry("v2")
    assert backups(path.parent) == ["opencode.json.sellbird-backup-20261211090000"]


def test_mcp_without_servers_gets_servers(tmp_path):
    path = write(tmp_path, '{\n  "mcp": {\n    "timeout": {"startup": 45000}\n  }\n}\n')
    mi.apply_change(plan(tmp_path), now=NOW)
    got = parse(path)
    assert got["mcp"]["timeout"] == {"startup": 45000}
    assert got["mcp"]["servers"]["sellbird"] == mi.opencode_entry("v2")


def test_jsonc_comments_and_trailing_commas_are_kept(tmp_path):
    text = (
        '{\n'
        '  // my settings\n'
        '  "$schema": "https://opencode.ai/config.json",\n'
        '  /* a block\n'
        '     comment */\n'
        '  "mcp": {\n'
        '    "servers": {\n'
        '      "other": { "type": "local", "command": ["node", "x.js"], },\n'
        '    },\n'
        '  },\n'
        '}\n'
    )
    path = write(tmp_path, text)
    mi.apply_change(plan(tmp_path), now=NOW)
    got = read(path)
    assert "// my settings" in got and "/* a block" in got
    assert '"command": ["node", "x.js"],' in got          # untouched, comma kept
    doc = parse(path)
    assert doc["mcp"]["servers"]["other"]["command"] == ["node", "x.js"]
    assert doc["mcp"]["servers"]["sellbird"] == mi.opencode_entry("v2")

    # And out again, byte for byte apart from the removed member.
    mi.apply_change(plan(tmp_path, install=False), now=NOW)
    assert read(path) == text
    assert plan(tmp_path, install=False).action == "none"


def test_four_space_indentation_is_followed(tmp_path):
    write(tmp_path, '{\n    "mcp": {\n        "servers": {\n        }\n    }\n}\n')
    mi.apply_change(plan(tmp_path), now=NOW)
    lines = read(cfg(tmp_path)).splitlines()
    assert '            "sellbird": {' in lines


def test_crlf_and_byte_order_mark_are_preserved(tmp_path):
    path = write(tmp_path, '\ufeff{\r\n  "mcp": {\r\n    "servers": {}\r\n  }\r\n}\r\n')
    mi.apply_change(plan(tmp_path), now=NOW)
    data = path.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")
    assert b"\n" not in data.replace(b"\r\n", b"")
    assert parse(path)["mcp"]["servers"]["sellbird"] == mi.opencode_entry("v2")


# ── V1: mcp.<name> ──

V1_TEXT = (
    '{\n'
    '  "mcp": {\n'
    '    "other": { "type": "local", "command": ["node", "x.js"] },\n'
    '    "sellbird": {\n'
    '      "type": "local",\n'
    '      "command": ["/old/python", "-m", "sellbird", "mcp"],\n'
    '      "environment": {"SELLBIRD_HOME": "/old"},\n'
    '      "enabled": true\n'
    '    }\n'
    '  }\n'
    '}\n'
)


def test_v1_shape_is_detected_from_the_file(tmp_path):
    path = write(tmp_path, V1_TEXT)
    runner = FakeRunner("2.0.27")            # the file still decides
    change = plan(tmp_path, runner=runner)
    assert change.schema == "v1"
    assert change.action == "replace"        # our old entry is replaced
    assert runner.calls == []                # planning never ran the CLI
    mi.apply_change(change, now=NOW)
    got = parse(path)
    assert got["mcp"]["other"]["command"] == ["node", "x.js"]
    assert got["mcp"]["sellbird"] == mi.opencode_entry("v1")
    assert "servers" not in got["mcp"]
    assert plan(tmp_path, install=False).action == "remove"


def test_v1_new_entry_is_created_for_an_old_cli(tmp_path):
    write(tmp_path, '{\n  "mcp": {}\n}\n')
    change = plan(tmp_path, runner=FakeRunner("1.5.2"))
    assert change.schema == "v1"
    mi.apply_change(change, now=NOW)
    got = parse(cfg(tmp_path))
    assert got["mcp"]["sellbird"] == mi.opencode_entry("v1")
    assert got["mcp"]["sellbird"]["enabled"] is True


def test_schema_comes_from_the_cli_version_when_the_file_is_silent(tmp_path):
    write(tmp_path, "{}\n")
    assert plan(tmp_path, runner=FakeRunner("1.5.2")).schema == "v1"
    assert plan(tmp_path, runner=FakeRunner("2.0.27")).schema == "v2"


# ── Refusals and safety ──

def test_no_opencode_is_refused(tmp_path):
    change = plan(tmp_path, which=no_cli)
    assert change.action == "refuse"
    assert change.reason == mi.REFUSE_NO_OPENCODE
    assert not (tmp_path / "opencode").exists()


def test_config_folder_alone_counts_as_installed(tmp_path):
    (tmp_path / "opencode").mkdir()
    change = plan(tmp_path, which=no_cli)
    assert change.action == "add"


def test_foreign_entry_is_refused_in_both_shapes(tmp_path):
    foreign = {"type": "remote", "url": "https://app.example.com/mcp"}
    for text in (json.dumps({"mcp": {"servers": {"sellbird": foreign}}}),
                 json.dumps({"mcp": {"sellbird": foreign}})):
        path = write(tmp_path, text)
        before = path.read_bytes()
        for change in (plan(tmp_path), plan(tmp_path, install=False)):
            assert change.action == "refuse"
            assert change.reason == mi.REFUSE_FOREIGN_OPENCODE
            mi.apply_change(change, now=NOW)
        assert path.read_bytes() == before
        assert backups(path.parent) == []


def test_invalid_json_is_left_alone(tmp_path):
    path = write(tmp_path, '{"mcp": {"servers": {oops')
    change = plan(tmp_path)
    assert change.action == "refuse"
    assert change.reason == mi.REFUSE_BAD_OPENCODE
    mi.apply_change(change, now=NOW)
    assert read(path) == '{"mcp": {"servers": {oops'


def test_duplicate_keys_are_refused(tmp_path):
    path = write(tmp_path, '{"mcp": {"sellbird": {"command": "a"}, '
                            '"sellbird": {"command": "b"}}}')
    before = path.read_bytes()
    with pytest.raises(mi.InstallError):
        mi._opencode_new_text("remove", read(path), "v1")
    assert path.read_bytes() == before


def test_a_non_object_mcp_or_servers_is_refused(tmp_path):
    for text in ('{"mcp": "nope"}', '{"mcp": {"servers": "nope"}}',
                 '{"mcp": {"servers": {"sellbird": "nope"}}}'):
        path = write(tmp_path, text)
        before = path.read_bytes()
        change = plan(tmp_path)
        if change.action == "refuse":
            mi.apply_change(change, now=NOW)
        else:
            assert change.action in ("add", "replace")
            with pytest.raises(mi.InstallError):
                mi.apply_change(change, now=NOW)
        assert path.read_bytes() == before
        assert backups(path.parent) == []


@pytest.mark.skipif(__import__("sys").platform == "win32",
                    reason="symlinks need privileges on Windows")
def test_symlinked_config_is_refused(tmp_path):
    real = tmp_path / "real.json"
    real.write_text("{}", encoding="utf-8")
    cfg(tmp_path).parent.mkdir(parents=True)
    cfg(tmp_path).symlink_to(real)
    change = plan(tmp_path)
    assert change.action == "refuse"
    assert "symlink" in change.reason
    assert real.read_text(encoding="utf-8") == "{}"


def test_failed_verification_restores_the_file(tmp_path, monkeypatch):
    path = write(tmp_path, '{\n  "mcp": {"servers": {"other": {"command": "x"}}}\n}\n')
    before = path.read_bytes()
    change = plan(tmp_path)
    monkeypatch.setattr(mi, "_write_atomic",
                        lambda target, text: target.write_text('{"changed": true}',
                                                               encoding="utf-8"))
    with pytest.raises(mi.InstallVerifyFailed):
        mi.apply_change(change, now=NOW)
    assert path.read_bytes() == before


def test_jsonc_file_name_is_used_when_that_is_what_exists(tmp_path):
    path = write(tmp_path, '{\n  "mcp": {\n    "servers": {}\n  }\n}\n',
                 name="opencode.jsonc")
    change = plan(tmp_path)
    assert change.path == path
    mi.apply_change(change, now=NOW)
    assert parse(path)["mcp"]["servers"]["sellbird"] == mi.opencode_entry("v2")


def test_is_ours_and_same():
    assert mi._is_ours_opencode({"command": ["/x/python", "-P", "-m", "sellbird", "mcp"]})
    assert mi._is_ours_opencode({"command": ["/x/python", "-m", "sellbird", "mcp"]})
    assert mi._is_ours_opencode({"command": ["/x/bin/sellbird", "mcp"]})
    assert mi._is_ours_opencode({"command": ["C:\\x\\sellbird.exe", "mcp"]})
    assert not mi._is_ours_opencode({"command": ["npx", "sellbird"]})
    assert not mi._is_ours_opencode({"command": "/x/sellbird mcp"})
    assert not mi._is_ours_opencode("nope")
    assert mi._same_opencode({**mi.opencode_entry("v2"), "enabled": False}, "v2")
    assert not mi._same_opencode({**mi.opencode_entry("v2"), "command": ["x"]}, "v2")


def test_entry_holds_no_token_and_names_the_home():
    entry = mi.opencode_entry("v2")
    assert entry["command"][-3:] == ["-m", "sellbird", "mcp"]
    assert entry["environment"] == {"SELLBIRD_HOME": str(mi.PROJECT_ROOT)}
    assert "token" not in json.dumps(entry).lower()


def test_print_config_carries_the_opencode_snippet():
    assert '"mcp"' in mi.print_config()
    assert '"servers"' in mi.print_config()


# ── The command and sellbird connect ──

def test_cli_installs_opencode(tmp_path):
    lines = []
    code = mi.run_command("install", "opencode", yes=True, home=tmp_path,
                          env=env(tmp_path), which=lambda n: "/bin/opencode",
                          runner=FakeRunner(), isatty=lambda: False, out=lines.append,
                          now=NOW)
    assert code == 0
    assert "Added Sellbird to OpenCode." in "\n".join(lines)
    assert parse(cfg(tmp_path))["mcp"]["servers"]["sellbird"] == mi.opencode_entry("v2")


def test_connect_detects_and_adds_opencode(tmp_path):
    found = connect.detect(home=tmp_path, env=env(tmp_path),
                           which=lambda n: "/bin/opencode" if n == "opencode" else None,
                           platform="darwin")
    assert found == ["opencode"]
    lines = []
    code = connect.run_command(None, home=tmp_path, env=env(tmp_path),
                               which=lambda n: "/bin/opencode" if n == "opencode" else None,
                               runner=FakeRunner(), platform="darwin", isatty=lambda: True,
                               ask=lambda q: "y", out=lines.append, now=NOW)
    assert code == 0
    assert "Connect Sellbird to: OpenCode" in "\n".join(lines)
    assert parse(cfg(tmp_path))["mcp"]["servers"]["sellbird"] == mi.opencode_entry("v2")
    # And the dashboard row.
    rows = connect.agent_states(home=tmp_path, env=env(tmp_path),
                                which=lambda n: "/bin/opencode" if n == "opencode" else None,
                                runner=FakeRunner(), platform="darwin")
    assert [(r["agent"], r["state"], r["action"]) for r in rows] == \
        [("opencode", "connected", "remove")]


def test_connect_remove_takes_only_ours(tmp_path):
    write(tmp_path, json.dumps({"mcp": {"servers": {
        "other": {"type": "local", "command": ["node", "x.js"]},
        "sellbird": mi.opencode_entry("v2")}}}, indent=2))
    lines = []
    code = connect.run_command("opencode", remove=True, yes=True, home=tmp_path,
                               env=env(tmp_path), which=lambda n: "/bin/opencode",
                               runner=FakeRunner(), platform="darwin",
                               isatty=lambda: True, ask=lambda q: "y", out=lines.append,
                               now=NOW)
    assert code == 0
    assert parse(cfg(tmp_path))["mcp"]["servers"] == \
        {"other": {"type": "local", "command": ["node", "x.js"]}}
