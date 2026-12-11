"""OpenCode adapter - Sellbird's opt-in brain on an OpenCode install.

Each call starts a private ``opencode serve`` on a loopback, ephemeral port,
sends one stateless generation and throws the whole runtime away. The prompt
never touches argv (it is the request body), and the model is given no tools at
all: ``POST /api/experimental/generate`` is a plain text-in/text-out endpoint,
not a session with an agent.

Isolation comes from where the server looks, not from asking it nicely:

- ``OPENCODE_CONFIG_DIR`` points at a temporary folder holding one empty
  ``opencode.json``, so the operator's own config, MCP servers, plugins, agents,
  commands, skills and instruction files are never loaded;
- the working directory is a fresh empty folder, so no ``opencode.json`` or
  ``AGENTS.md`` is discovered walking up from it;
- ``OPENCODE_DB`` points at a temporary database, so the calls leave nothing in
  the operator's session history;
- only the operator's credentials are used as they are (the data folder is not
  redirected); Sellbird never writes to their auth file.

Before a prompt is sent, the runtime must prove this:

1. The installed CLI is a major version whose HTTP surface Sellbird has
   verified (``SUPPORTED_MAJOR``), because the API changed between 1 and 2.
2. The server reports the generate endpoint in its OpenAPI document.
3. ``GET /api/config`` shows no MCP servers, no plugins and no instructions
   from any layer (a managed config that adds them fails the call), and
   ``GET /api/mcp`` lists none.

A refusal is remembered until the executable or the login changes, like the
Codex adapter, so a persistent problem doesn't start a server every heartbeat.
"""

import asyncio
import base64
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

logger = logging.getLogger("sellbird.opencode")

RUNTIME_PREFIX = "sellbird-opencode-"
HOST = "127.0.0.1"
GENERATE_PATHS = ("/api/experimental/generate/text", "/api/experimental/generate")
SUPPORTED_MAJOR = (2,)
OPENCODE_INSTALL_HINT = ("Install OpenCode (https://opencode.ai/docs) and sign in to a "
                         "provider with `opencode auth login`.")
KILL_WAIT_SECONDS = 5.0

# Variables that would inject configuration into the private runtime, or tie it
# to the operator's own OpenCode session (Sellbird may itself be started from an
# OpenCode terminal). Credentials and proxies stay as they are: the runtime
# reads the same auth file they do.
STRIPPED_ENV = (
    "OPENCODE",
    "OPENCODE_SESSION_ID",
    "OPENCODE_TERMINAL",
    "OPENCODE_SERVER",
    "OPENCODE_SERVICE",
    "OPENCODE_PORT",
    "OPENCODE_HOSTNAME",
    "OPENCODE_CONFIG",
    "OPENCODE_CONFIG_CONTENT",
    "OPENCODE_CLI_CONFIG_CONTENT",
)


class OpenCodeError(Exception):
    """A call couldn't be made. ``kind`` says whether retrying can help."""

    def __init__(self, message: str, kind: str = "runtime", retryable: bool = False):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


def _setup_error(message: str) -> OpenCodeError:
    return OpenCodeError(message, kind="setup", retryable=False)


def _isolation_error(message: str) -> OpenCodeError:
    return OpenCodeError(message, kind="isolation", retryable=False)


def _timeout_error() -> OpenCodeError:
    return OpenCodeError("OpenCode call timed out.", kind="runtime", retryable=True)


@dataclass
class OpenCodeResult:
    text: str
    model: str = ""
    duration_ms: int = 0


# -- Finding the CLI --

_SHIM_TARGET_RE = re.compile(r'"([^"]*?opencode\.exe)"', re.IGNORECASE)
_PLATFORM = sys.platform


def _shim_target(shim: Path) -> Path | None:
    """The native exe an npm .cmd/.ps1 shim launches, if it can be read."""
    try:
        text = shim.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = _SHIM_TARGET_RE.search(text)
    if match:
        target = re.sub(r"^%~?dp0%?[\\/]", "", match.group(1)).replace("\\", "/")
        path = Path(target)
        return path if path.is_absolute() else shim.parent / path
    fallback = shim.parent / "node_modules" / "@opencode" / "cli" / "bin" / "opencode.exe"
    return fallback if fallback.is_file() else None


def find_opencode(env: dict | None = None) -> str | None:
    """Full path of the ``opencode`` executable Sellbird will run.

    On Windows an npm install puts a ``.cmd`` shim on PATH; the native
    ``opencode.exe`` it wraps is preferred. The shim is still usable because
    Sellbird passes it no arguments containing spaces, but the exe is what the
    version and size checks can read.
    """
    path = (env if env is not None else os.environ).get("PATH")
    found = shutil.which("opencode", path=path)
    if not found or _PLATFORM != "win32" or not found.lower().endswith((".cmd", ".bat", ".ps1")):
        return found
    target = _shim_target(Path(found))
    return str(target) if target is not None and target.is_file() else found


def parse_cli_version(raw: str) -> str:
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", raw or "")
    return ".".join(group for group in match.groups() if group is not None) if match else ""


def require_supported_version(version: str) -> None:
    if not version:
        raise _setup_error("Could not read the OpenCode version. Update OpenCode and "
                           "try again.")
    major = int(version.split(".")[0])
    if major not in SUPPORTED_MAJOR:
        raise _setup_error(
            f"OpenCode {version} is not supported by Sellbird's OpenCode brain. "
            f"Supported major versions: {', '.join(map(str, SUPPORTED_MAJOR))}. "
            "Update OpenCode (`opencode upgrade`) and try again.")


def check_cli_version(exe: str | None = None, timeout: float = 30.0) -> str:
    path = exe or find_opencode()
    if not path:
        raise _setup_error(f"OpenCode CLI not found on PATH. {OPENCODE_INSTALL_HINT}")
    try:
        result = subprocess.run([path, "--version"], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        raise _setup_error(f"Could not run '{path} --version' ({type(e).__name__}).")
    if result.returncode != 0:
        raise _setup_error(f"'{path} --version' failed; update OpenCode and try again.")
    version = parse_cli_version(result.stdout or "")
    require_supported_version(version)
    return version


def _auth_paths() -> list[Path]:
    """Where OpenCode may keep its credential file on this platform."""
    paths = []
    if os.environ.get("OPENCODE_DATA"):
        paths.append(Path(os.environ["OPENCODE_DATA"]) / "auth.json")
    paths.append(Path.home() / ".local" / "share" / "opencode" / "auth.json")
    if sys.platform == "darwin":
        paths.append(Path.home() / "Library" / "Application Support" / "opencode"
                     / "auth.json")
    return paths


def fingerprint(exe: str | None = None) -> tuple:
    """Changes when the CLI or the login changes (used to re-check a pause)."""
    path = exe or find_opencode() or ""
    meta = None
    try:
        st = os.stat(os.path.realpath(path)) if path else None
        meta = (st.st_ino, st.st_size, st.st_mtime_ns) if st else None
    except OSError:
        pass
    auth = None
    for candidate in _auth_paths():
        try:
            ast = os.stat(candidate)
            auth = (str(candidate), ast.st_size, ast.st_mtime_ns)
            break
        except OSError:
            continue
    return (path, meta, auth)


# -- The private runtime --

def _private_config() -> str:
    """The one file the runtime will load: nothing, from nowhere."""
    return "{}\n"


def build_child_env(root: str, base: dict | None = None) -> dict:
    env = dict(os.environ if base is None else base)
    for key in STRIPPED_ENV:
        env.pop(key, None)
    env["OPENCODE_CONFIG_DIR"] = str(Path(root) / "config")
    env["OPENCODE_DB"] = str(Path(root) / "opencode.db")
    return env


def _auth_header(password: str) -> str:
    token = base64.b64encode(f"opencode:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


class _Server:
    """One private ``opencode serve`` process and its loopback URL/password."""

    def __init__(self, exe: str, root: Path):
        self.exe = exe
        self.root = root
        self.process: asyncio.subprocess.Process | None = None
        self.url = ""
        self._password = ""
        self._drains: list[asyncio.Task] = []
        self._stderr_tail = b""

    @property
    def headers(self) -> dict:
        return {"Authorization": _auth_header(self._password)}

    async def start(self, deadline: float) -> None:
        config = self.root / "config"
        workspace = self.root / "workspace"
        config.mkdir(parents=True, exist_ok=True)
        workspace.mkdir(parents=True, exist_ok=True)
        (config / "opencode.json").write_text(_private_config(), encoding="utf-8")
        env = build_child_env(str(self.root))
        self.process = await asyncio.create_subprocess_exec(
            self.exe, "serve", "--hostname", HOST, "--port", "0",
            cwd=str(workspace), env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=(_PLATFORM != "win32"),
        )
        await self._read_banner(deadline)
        self._drains.append(asyncio.create_task(self._drain(self.process.stdout)))
        self._drains.append(asyncio.create_task(self._drain_stderr(self.process.stderr)))

    async def _read_banner(self, deadline: float) -> None:
        assert self.process is not None and self.process.stdout is not None
        while not (self.url and self._password):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _timeout_error()
            line = await asyncio.wait_for(self.process.stdout.readline(), timeout=remaining)
            if not line:
                tail = self._stderr_tail.decode("utf-8", "replace").strip()
                raise _setup_error("OpenCode's server stopped before it was ready."
                                   + (f" ({tail[:300]})" if tail else ""))
            text = line.decode("utf-8", "replace").strip()
            match = re.match(r"server listening on (\S+)", text)
            if match:
                self.url = match.group(1).rstrip("/")
            match = re.match(r"server password (\S+)", text)
            if match:
                self._password = match.group(1)
        if not self.url.startswith(("http://127.0.0.1", "http://localhost")):
            raise _isolation_error("OpenCode's server did not bind to loopback.")

    async def _drain(self, stream) -> None:
        try:
            while await stream.readline():
                pass
        except (asyncio.CancelledError, ValueError):
            pass

    async def _drain_stderr(self, stream) -> None:
        try:
            while True:
                line = await stream.readline()
                if not line:
                    return
                self._stderr_tail = (self._stderr_tail + line)[-8192:]
        except (asyncio.CancelledError, ValueError, AttributeError):
            pass

    async def close(self) -> None:
        for task in self._drains:
            task.cancel()
        self._drains.clear()
        process = self.process
        if process is None:
            return
        if process.returncode is None:
            try:
                if _PLATFORM == "win32":
                    process.kill()
                else:
                    os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
        try:
            await asyncio.wait_for(process.wait(), timeout=KILL_WAIT_SECONDS)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass


async def _fetch(client: httpx.AsyncClient, method: str, url: str, **kwargs) -> httpx.Response:
    try:
        return await client.request(method, url, **kwargs)
    except httpx.HTTPError as e:
        raise OpenCodeError(f"OpenCode's server could not be reached ({type(e).__name__}).",
                            kind="runtime", retryable=True)


def _error_from(response: httpx.Response) -> OpenCodeError:
    """Map the server's error body to Sellbird's categories."""
    tag, message = "", ""
    try:
        payload = response.json()
        if isinstance(payload, dict):
            tag = str(payload.get("_tag") or "")
            message = str(payload.get("message") or "")
    except ValueError:
        pass
    detail = f"{tag}: {message}".strip(": ") or f"HTTP {response.status_code}"
    if response.status_code == 401 or tag == "UnauthorizedError":
        return OpenCodeError(f"OpenCode is not signed in ({detail}). Run 'opencode auth "
                             "login' and try again.", kind="auth")
    if tag in ("ProviderNotFoundError", "ModelNotFoundError", "UnsupportedModelError") \
            or response.status_code in (404, 422):
        return _setup_error(f"OpenCode refused the model ({detail}). Check brain.model "
                            "and the providers signed in to OpenCode.")
    if tag == "InvalidRequestError" or response.status_code == 400:
        return _setup_error(f"OpenCode rejected the request ({detail}). Sellbird's "
                            "OpenCode support may need updating for this version.")
    if response.status_code == 503 and "not available" in message.lower():
        return _setup_error(f"OpenCode can't use this model here ({detail}). Pick another "
                            "provider in OpenCode, or set brain.model.")
    return OpenCodeError(f"OpenCode call failed ({detail}).", kind="runtime", retryable=True)


@dataclass
class _Attestation:
    version: str = ""
    generate_path: str = ""


class OpenCodeClient:
    """Stateless, isolated generations through a private OpenCode server."""

    def __init__(self, model: str = "", exe_path: str | None = None,
                 native_home: Path | None = None):
        self.model = model
        self._exe_path = exe_path
        self.native_home = native_home
        self._lock: asyncio.Lock | None = None

    def _serialize(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def _resolve(self) -> str:
        path = self._exe_path or find_opencode()
        if not path:
            raise _setup_error(f"OpenCode CLI not found. {OPENCODE_INSTALL_HINT}")
        return path

    def model_ref(self) -> dict | None:
        """``provider/model`` or ``provider/model#variant`` as the API wants it."""
        if not self.model:
            return None
        name, _, variant = self.model.partition("#")
        provider, _, model_id = name.partition("/")
        if not provider or not model_id:
            raise _setup_error(
                f"brain.model '{self.model}' is not an OpenCode model reference. "
                "Use provider/model, for example 'anthropic/claude-sonnet-5-5'.")
        ref = {"providerID": provider, "id": model_id}
        if variant:
            ref["variant"] = variant
        return ref

    async def run(self, prompt: str, timeout: float, skip_if=None) -> OpenCodeResult:
        return await self._bounded(timeout, lambda deadline: self._run(prompt, deadline),
                                   skip_if)

    async def preflight(self, timeout: float = 120.0) -> None:
        await self._bounded(timeout, self._preflight)

    async def _bounded(self, timeout: float, work, skip_if=None):
        deadline = time.monotonic() + timeout
        try:
            async with asyncio.timeout(timeout):
                async with self._serialize():
                    reason = skip_if() if skip_if else ""
                    if reason:
                        raise OpenCodeError(reason, kind="paused")
                    return await work(deadline)
        except OpenCodeError:
            raise
        except TimeoutError:
            raise _timeout_error() from None
        except (OSError, ValueError, RuntimeError, EOFError) as e:
            raise OpenCodeError(f"OpenCode runtime failed ({type(e).__name__}).",
                                kind="runtime", retryable=True) from None

    async def _preflight(self, deadline: float) -> None:
        attestation = await self._attest(deadline)
        logger.info(
            f"OpenCode ready: {attestation.version}, stateless generate endpoint "
            f"{attestation.generate_path}, no MCP servers, no plugins, no instructions.")

    async def _attest(self, deadline: float) -> _Attestation:
        """Everything a real call checks, short of sending a prompt."""
        exe = self._resolve()
        version = await asyncio.to_thread(check_cli_version, exe)
        attestation = _Attestation(version=version)
        with tempfile.TemporaryDirectory(prefix=RUNTIME_PREFIX,
                                         ignore_cleanup_errors=True) as root:
            server = _Server(exe, Path(root))
            try:
                await server.start(deadline)
                self._require_loopback(server.url)
                attestation.generate_path = await self._attest_endpoint(server, deadline)
                await self._attest_config(server, deadline)
                await self._attest_mcp(server, deadline)
            finally:
                await server.close()
        return attestation

    @staticmethod
    def _require_loopback(url: str) -> None:
        if not url.startswith(("http://127.0.0.1", "http://localhost")):
            raise _isolation_error("OpenCode's server is not on loopback.")

    async def _attest_endpoint(self, server: _Server, deadline: float) -> str:
        """The generate route must exist, and be one Sellbird knows."""
        remaining = max(0.0, deadline - time.monotonic())
        timeout = httpx.Timeout(connect=5.0, read=remaining, write=5.0, pool=5.0)
        async with httpx.AsyncClient(timeout=timeout, headers=server.headers) as client:
            response = await _fetch(client, "GET", f"{server.url}/openapi.json")
        if response.status_code != 200:
            raise _error_from(response)
        try:
            spec = response.json()
        except ValueError:
            raise _isolation_error("OpenCode's OpenAPI document could not be read.")
        paths = spec.get("paths") if isinstance(spec, dict) else None
        if not isinstance(paths, dict):
            raise _isolation_error("OpenCode's OpenAPI document has no paths.")
        for path in GENERATE_PATHS:
            if path in paths:
                return path
        raise _setup_error(
            "OpenCode has no stateless generate endpoint. Update OpenCode; Sellbird's "
            "OpenCode brain needs one of: " + ", ".join(GENERATE_PATHS) + ".")

    async def _attest_config(self, server: _Server, deadline: float) -> None:
        remaining = max(0.0, deadline - time.monotonic())
        timeout = httpx.Timeout(connect=5.0, read=remaining, write=5.0, pool=5.0)
        async with httpx.AsyncClient(timeout=timeout, headers=server.headers) as client:
            response = await _fetch(client, "GET", f"{server.url}/api/config")
        if response.status_code != 200:
            raise _error_from(response)
        try:
            payload = response.json()
        except ValueError:
            raise _isolation_error("OpenCode's effective config could not be read.")
        entries = payload if isinstance(payload, list) else [payload]
        for entry in entries:
            info = entry.get("info") if isinstance(entry, dict) else None
            if not isinstance(info, dict):
                continue
            mcp = info.get("mcp")
            if isinstance(mcp, dict):
                if set(mcp) - {"servers", "timeout", "timeouts"}:
                    raise _isolation_error(
                        "OpenCode's configuration adds an MCP server, so Sellbird "
                        "won't send a prompt through it. Remove it from the "
                        "managed/global config and try again.")
                servers = mcp.get("servers")
                if servers and not isinstance(servers, dict):
                    raise _isolation_error(
                        "OpenCode's configuration adds an MCP server, so Sellbird "
                        "won't send a prompt through it.")
                if servers:
                    raise _isolation_error(
                        "OpenCode's configuration adds an MCP server, so Sellbird "
                        "won't send a prompt through it. Remove it from the "
                        "managed/global config and try again.")
            if info.get("plugins"):
                raise _isolation_error(
                    "OpenCode's configuration loads a plugin, so Sellbird won't send a "
                    "prompt through it.")
            if info.get("instructions"):
                raise _isolation_error(
                    "OpenCode's configuration loads extra instruction files, so Sellbird "
                    "won't send a prompt through it.")

    async def _attest_mcp(self, server: _Server, deadline: float) -> None:
        remaining = max(0.0, deadline - time.monotonic())
        timeout = httpx.Timeout(connect=5.0, read=remaining, write=5.0, pool=5.0)
        async with httpx.AsyncClient(timeout=timeout, headers=server.headers) as client:
            response = await _fetch(client, "GET", f"{server.url}/api/mcp")
        if response.status_code != 200:
            raise _error_from(response)
        try:
            payload = response.json()
        except ValueError:
            raise _isolation_error("OpenCode's MCP list could not be read.")
        data = payload.get("data") if isinstance(payload, dict) else payload
        if data:
            raise _isolation_error(
                "OpenCode reports an MCP server in the private runtime, so Sellbird "
                "won't send a prompt through it.")

    async def _run(self, prompt: str, deadline: float) -> OpenCodeResult:
        exe = self._resolve()
        started = time.monotonic()
        result = await self._attest_and_generate(exe, prompt, deadline)
        result.duration_ms = result.duration_ms or int((time.monotonic() - started) * 1000)
        return result

    async def _attest_and_generate(self, exe: str, prompt: str, deadline: float) -> OpenCodeResult:
        model = self.model_ref()
        with tempfile.TemporaryDirectory(prefix=RUNTIME_PREFIX,
                                         ignore_cleanup_errors=True) as root:
            server = _Server(exe, Path(root))
            try:
                await server.start(deadline)
                self._require_loopback(server.url)
                path = await self._attest_endpoint(server, deadline)
                await self._attest_config(server, deadline)
                await self._attest_mcp(server, deadline)
                # Isolation verified - only now does untrusted text leave Sellbird.
                body = {"prompt": prompt}
                if model:
                    body["model"] = model
                remaining = max(0.0, deadline - time.monotonic())
                timeout = httpx.Timeout(connect=5.0, read=remaining, write=30.0, pool=5.0)
                async with httpx.AsyncClient(timeout=timeout, headers=server.headers) as client:
                    response = await _fetch(client, "POST", f"{server.url}{path}", json=body)
                if response.status_code != 200:
                    raise _error_from(response)
                try:
                    payload = response.json()
                except ValueError:
                    raise OpenCodeError("OpenCode returned something other than JSON.",
                                        kind="runtime", retryable=True)
                try:
                    text = payload["data"]["text"]
                except (KeyError, TypeError):
                    raise OpenCodeError("OpenCode returned no text.", kind="runtime",
                                        retryable=True)
                if not isinstance(text, str):
                    raise OpenCodeError("OpenCode returned no text.", kind="runtime",
                                        retryable=True)
                return OpenCodeResult(text=text, model=self.model)
            finally:
                await server.close()

    def fingerprint(self) -> tuple:
        return fingerprint(self._exe_path)
