"""OpenCode as a brain provider: stateless generation through a private server.

No real `opencode` runs here: a stand-in HTTP server answers the same routes,
and the runtime module's process/version lookups are stubbed.
"""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio

import sellbird.brain as brain_mod
import sellbird.opencode as oc
from sellbird.brain import Brain
from sellbird.config import BrainConfig
from sellbird.opencode import OpenCodeClient, OpenCodeError, OpenCodeResult


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        state = self.server.state
        state["requests"].append(("GET", self.path, dict(self.headers)))
        if self.path == "/openapi.json":
            return self._send(200, state["openapi"])
        if self.path == "/api/config":
            return self._send(200, state["config"])
        if self.path == "/api/mcp":
            return self._send(200, state["mcp"])
        return self._send(404, {"_tag": "NotFoundError", "message": "no"})

    def do_POST(self):
        state = self.server.state
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        state["requests"].append(("POST", self.path, dict(self.headers), raw))
        if state["generate_status"] != 200:
            return self._send(state["generate_status"], state["generate_error"])
        return self._send(200, {"data": {"text": state["text"]}})


@pytest.fixture
def fake_server():
    state = {
        "openapi": {"paths": {"/api/experimental/generate": {}}},
        "config": [{"type": "document", "path": "/tmp/opencode.json", "info": {}}],
        "mcp": {"data": []},
        "requests": [],
        "generate_status": 200,
        "generate_error": {},
        "text": "SELLBIRD_READY",
        "served": 0,
    }
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.state = state
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state["url"] = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


class FakeServer:
    """Stands in for a private `opencode serve` process."""

    state = None

    def __init__(self, exe, root):
        self.exe = exe
        self.root = Path(root)
        self.url = FakeServer.state["url"]
        self.headers = {"Authorization": "Basic b3BlbmNvZGU6cHc="}
        self.closed = False

    async def start(self, deadline):
        FakeServer.state["served"] += 1
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        (self.root / "workspace").mkdir(parents=True, exist_ok=True)

    async def close(self):
        self.closed = True


@pytest.fixture
def client(fake_server, monkeypatch):
    FakeServer.state = fake_server
    monkeypatch.setattr(oc, "_Server", FakeServer)
    monkeypatch.setattr(oc, "find_opencode", lambda env=None: "/fake/opencode")
    monkeypatch.setattr(oc, "check_cli_version", lambda exe=None, timeout=30: "2.0.27")
    return OpenCodeClient()


# ── the call ──

def test_generation_returns_text_and_sends_the_prompt_in_the_body(client, fake_server):
    result = asyncio.run(client.run("hello prospect", timeout=10))
    assert isinstance(result, OpenCodeResult)
    assert result.text == "SELLBIRD_READY"
    posts = [r for r in fake_server["requests"] if r[0] == "POST"]
    assert [p[1] for p in posts] == ["/api/experimental/generate"]
    body = json.loads(posts[0][3])
    assert body == {"prompt": "hello prospect"}      # no model: the default
    assert posts[0][2]["Authorization"].startswith("Basic ")


def test_model_reference_is_sent_when_configured(fake_server, monkeypatch):
    FakeServer.state = fake_server
    monkeypatch.setattr(oc, "_Server", FakeServer)
    monkeypatch.setattr(oc, "find_opencode", lambda env=None: "/fake/opencode")
    monkeypatch.setattr(oc, "check_cli_version", lambda exe=None, timeout=30: "2.0.27")
    client = OpenCodeClient(model="anthropic/claude-sonnet-5-5#high")
    asyncio.run(client.run("hi", timeout=10))
    body = json.loads([r for r in fake_server["requests"] if r[0] == "POST"][0][3])
    assert body["model"] == {"providerID": "anthropic", "id": "claude-sonnet-5-5",
                             "variant": "high"}


def test_model_ref_rejects_an_unqualified_name():
    with pytest.raises(OpenCodeError) as err:
        OpenCodeClient(model="gpt-5.5").model_ref()
    assert err.value.kind == "setup"
    assert "provider/model" in str(err.value)


def test_config_accepts_an_opencode_model_reference():
    cfg = BrainConfig(provider="opencode", model="anthropic/claude-sonnet-5-5#high")
    assert cfg.model == "anthropic/claude-sonnet-5-5#high"
    assert BrainConfig(provider="opencode").model == ""


# ── preflight ──

def test_preflight_checks_without_sending_a_prompt(client, fake_server):
    asyncio.run(client.preflight())
    paths = [r[1] for r in fake_server["requests"]]
    assert "/openapi.json" in paths and "/api/config" in paths and "/api/mcp" in paths
    assert not [r for r in fake_server["requests"] if r[0] == "POST"]


def test_an_mcp_server_in_the_effective_config_is_refused(client, fake_server):
    fake_server["config"] = [{"type": "document", "path": "x",
                              "info": {"mcp": {"servers": {"x": {"type": "local"}}}}}]
    with pytest.raises(OpenCodeError) as err:
        asyncio.run(client.preflight())
    assert err.value.kind == "isolation"
    assert "MCP server" in str(err.value)
    assert not [r for r in fake_server["requests"] if r[0] == "POST"]


def test_a_plugin_in_the_effective_config_is_refused(client, fake_server):
    fake_server["config"] = [{"type": "document", "path": "x",
                              "info": {"plugins": ["some-plugin"]}}]
    with pytest.raises(OpenCodeError) as err:
        asyncio.run(client.preflight())
    assert err.value.kind == "isolation"
    assert "plugin" in str(err.value)


def test_instructions_in_the_effective_config_are_refused(client, fake_server):
    fake_server["config"] = [{"type": "document", "path": "x",
                              "info": {"instructions": ["CLAUDE.md"]}}]
    with pytest.raises(OpenCodeError) as err:
        asyncio.run(client.preflight())
    assert err.value.kind == "isolation"
    assert "instruction" in str(err.value)


def test_an_mcp_server_reported_by_the_api_is_refused(client, fake_server):
    fake_server["mcp"] = {"data": [{"name": "x", "status": "connected"}]}
    with pytest.raises(OpenCodeError) as err:
        asyncio.run(client.preflight())
    assert err.value.kind == "isolation"


def test_an_empty_servers_map_with_timeouts_is_allowed(client, fake_server):
    fake_server["config"] = [{"type": "document", "path": "x",
                              "info": {"mcp": {"servers": {},
                                               "timeout": {"startup": 45000}}}}]
    asyncio.run(client.preflight())     # must not raise


def test_missing_generate_endpoint_is_a_setup_error(client, fake_server):
    fake_server["openapi"] = {"paths": {"/api/session": {}}}
    with pytest.raises(OpenCodeError) as err:
        asyncio.run(client.preflight())
    assert err.value.kind == "setup"
    assert "stateless generate" in str(err.value)


def test_a_non_loopback_server_is_refused(fake_server, monkeypatch):
    FakeServer.state = {**fake_server, "url": "http://0.0.0.0:1234"}
    monkeypatch.setattr(oc, "_Server", FakeServer)
    monkeypatch.setattr(oc, "find_opencode", lambda env=None: "/fake/opencode")
    monkeypatch.setattr(oc, "check_cli_version", lambda exe=None, timeout=30: "2.0.27")
    with pytest.raises(OpenCodeError) as err:
        asyncio.run(OpenCodeClient().preflight())
    assert err.value.kind == "isolation"


def test_an_unsupported_major_version_is_refused(monkeypatch):
    monkeypatch.setattr(oc, "find_opencode", lambda env=None: "/fake/opencode")
    monkeypatch.setattr(oc, "check_cli_version", lambda exe=None, timeout=30: "1.5.2")
    # check_cli_version is the real one in production; here the version rule
    # itself is what matters.
    with pytest.raises(OpenCodeError) as err:
        oc.require_supported_version("1.5.2")
    assert err.value.kind == "setup"
    assert "not supported" in str(err.value)


# ── error mapping ──

@pytest.mark.parametrize("status,tag,message,kind,retryable", [
    (401, "UnauthorizedError", "no", "auth", False),
    (404, "ModelNotFoundError", "no", "setup", False),
    (400, "InvalidRequestError", "Expected a valid JSON body", "setup", False),
    (503, "ServiceUnavailableError", "This model is not available in your country",
     "setup", False),
    (502, "ProviderRequestError", "upstream broke", "runtime", True),
    (503, "ServiceUnavailableError", "try later", "runtime", True),
])
def test_errors_are_classified(client, fake_server, status, tag, message, kind, retryable):
    fake_server["generate_status"] = status
    fake_server["generate_error"] = {"_tag": tag, "message": message}
    with pytest.raises(OpenCodeError) as err:
        asyncio.run(client.run("hi", timeout=10))
    assert err.value.kind == kind
    assert err.value.retryable is retryable


def test_a_timeout_is_retryable(client, fake_server, monkeypatch):
    async def slow(self, exe, prompt, deadline):
        await asyncio.sleep(5)
    monkeypatch.setattr(OpenCodeClient, "_attest_and_generate", slow)
    with pytest.raises(OpenCodeError) as err:
        asyncio.run(client.run("hi", timeout=0.2))
    assert err.value.kind == "runtime" and err.value.retryable


# ── the private runtime ──

def test_the_child_environment_is_private():
    env = oc.build_child_env("/tmp/root", base={"PATH": "/bin", "OPENCODE_CONFIG": "x",
                                                "OPENCODE_SESSION_ID": "ses_1",
                                                "HOME": "/home/me"})
    assert env["OPENCODE_CONFIG_DIR"] == str(Path("/tmp/root") / "config")
    assert env["OPENCODE_DB"] == str(Path("/tmp/root") / "opencode.db")
    assert "OPENCODE_CONFIG" not in env and "OPENCODE_SESSION_ID" not in env
    assert env["HOME"] == "/home/me" and env["PATH"] == "/bin"
    assert json.loads(oc._private_config()) == {}


def test_windows_npm_shim_resolves_to_the_native_exe(tmp_path, monkeypatch):
    monkeypatch.setattr(oc, "_PLATFORM", "win32")
    bin_dir = tmp_path / "bin"
    exe = bin_dir / "node_modules" / "@opencode" / "cli" / "bin" / "opencode.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"x")
    shim = bin_dir / "opencode.cmd"
    shim.write_text(
        '@ECHO off\nGOTO start\n:start\n"%dp0%\\node_modules\\@opencode\\cli\\bin\\opencode.exe" %*\n',
        encoding="utf-8")
    monkeypatch.setattr(oc.shutil, "which",
                        lambda name, path=None: str(shim) if name == "opencode" else None)
    assert oc.find_opencode() == str(exe)


def test_version_parsing():
    assert oc.parse_cli_version("2.0.27") == "2.0.27"
    assert oc.parse_cli_version("opencode v2.1.0\n") == "2.1.0"
    assert oc.parse_cli_version("") == ""


# ── brain wiring ──

class FakeState:
    def __init__(self):
        self.calls = []
        self.events = []

    async def increment_usage(self, provider="claude"):
        self.calls.append(provider)

    async def record_usage_event(self, **kwargs):
        self.events.append(kwargs)
        return True

    async def get_setting(self, key):
        return ""


class FakeClient:
    def __init__(self, results):
        self.results = list(results)
        self.prompts = []

    def fingerprint(self):
        return ("fake",)

    async def run(self, prompt, timeout, skip_if=None):
        self.prompts.append(prompt)
        item = self.results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest_asyncio.fixture
async def brain(monkeypatch):
    monkeypatch.setattr(brain_mod, "RETRY_BASE_DELAY", 0)
    return Brain(FakeState(), BrainConfig(provider="opencode", model="anthropic/x"))


def test_brain_routes_to_opencode_and_records_usage(brain):
    brain.opencode = FakeClient([OpenCodeResult(text="hello", model="anthropic/x",
                                                duration_ms=120)])
    assert asyncio.run(brain.think("prompt", session_id="sellbird-writer")) == "hello"
    assert brain.state.calls == ["opencode"]
    [event] = brain.state.events
    assert event["provider"] == "opencode"
    assert event["source"] == "opencode_generate"
    assert event["agent"] == "writer"
    assert event["duration_ms"] == 120


def test_brain_retries_a_transient_failure(brain):
    brain.opencode = FakeClient([
        OpenCodeError("nope", kind="runtime", retryable=True),
        OpenCodeResult(text="second time"),
    ])
    assert asyncio.run(brain.think("prompt", max_retries=1)) == "second time"
    assert len(brain.opencode.prompts) == 2


def test_brain_pauses_on_a_persistent_failure(brain):
    brain.opencode = FakeClient([OpenCodeError("sign in", kind="auth")])
    assert asyncio.run(brain.think("prompt")) == ""
    assert "sign in" in brain.paused_reason
    assert brain.unavailable
    # While paused, no new runtime is started.
    assert asyncio.run(brain.think("again")) == ""
    assert len(brain.opencode.prompts) == 1


def test_brain_has_no_quota_windows_and_budgets_by_calls(brain):
    async def usage(provider="claude"):
        return 3
    brain.state.get_usage_today = usage
    assert asyncio.run(brain.is_within_budget(max_daily_calls=5)) is True
    assert asyncio.run(brain.is_within_budget(max_daily_calls=3)) is False
    assert brain.provider_label == "OpenCode"
