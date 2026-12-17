# Troubleshooting

## Troubleshooting

**`command not found: inroad` / `'inroad' is not recognized`** — Activate the virtual environment in that terminal first: `source .venv/bin/activate` (macOS/Linux), `.\.venv\Scripts\Activate.ps1` (Windows PowerShell) or `.venv\Scripts\activate.bat` (Windows Command Prompt). Your prompt should then show `(.venv)`. Or call the executable directly from the Inroad folder: `.\.venv\Scripts\inroad.exe <command>`.

**Windows PowerShell: "running scripts is disabled on this system"** — Allow scripts for this window only, then activate again: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` and `.\.venv\Scripts\Activate.ps1`. To allow your own scripts permanently, use `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned` once. In Command Prompt (cmd), use `.venv\Scripts\activate.bat` instead — cmd does not understand `.ps1` files (it asks "how do you want to open this file", as can double-clicking `Activate.ps1`).

**`ModuleNotFoundError: No module named 'inroad'` after install (macOS)** — Python 3.13 silently ignores `.pth` files carrying the macOS hidden flag, and some Macs propagate that flag into `.venv`. Run `inroad install` again (it auto-fixes), or: `ln -s "$(pwd)/inroad" .venv/lib/python3.13/site-packages/inroad`

**`externally-managed-environment`** — Use a venv, not system Python.

**`SyntaxError` or odd `ImportError`s right after install (macOS)** — Your venv is Python 3.9. `python3 -m venv` builds from `/usr/bin/python3`, which macOS keeps at 3.9. Check with `.venv/bin/python -V`, then rebuild: `rm -rf .venv && python3.13 -m venv .venv && source .venv/bin/activate && pip install -e .`

**Claude headless mode fails** — `claude login`, and confirm the subscription is active. Test with `claude -p "say hi"`. In Docker, mount `~/.claude` into the container (writable: the CLI refreshes its login there). If the log says the Claude CLI "lacks --safe-mode" (or another flag), run `claude update` (in Docker, rebuild the image); Inroad resumes on its own. If your Claude login depends on `env` or `apiKeyHelper` entries in your Claude settings files, set those variables in Inroad's environment instead: Inroad's calls don't read settings files. `inroad status --check` confirms the CLI without sending a prompt.

**Dashboard says "locked"** — Open the link `inroad dashboard` printed (or `inroad dashboard --url`). If it says the token file can't be used, follow the message: usually delete `data/dashboard-token` and restart the dashboard. Visit it as `127.0.0.1` or `localhost`; other host names are refused.

**Codex calls fail** — Read the log line; every Codex error says what to do. "Not logged in" or "expired or is due for renewal" → use Codex once or run `codex login` with ChatGPT. "Hasn't been verified with Inroad" → install the supported Codex version named in the message. "Isolation could not be verified" → a Codex config layer outside your `~/.codex` (for example a managed or `/etc/codex` config) forces a tool, hook, MCP server, instructions or custom endpoint back on; Inroad refuses to send prompts until it's gone. Model catalog errors → choose an available model ID from the catalog shown in the message, or leave `brain.model` blank to select a listed model. Inroad never switches to Claude or OpenCode on its own.

**OpenCode calls fail** — With `brain.provider: opencode`, check that OpenCode is installed, updated (`opencode upgrade`) and signed in to a provider (`opencode auth login`). If you set `brain.model`, use `provider/model` with an optional `#variant` (for example `anthropic/claude-sonnet-5-5#high`); leave it blank to use OpenCode's default model. `inroad status --check` proves the CLI, the private loopback server and the generate endpoint without sending a prompt. OpenCode reports no subscription windows, so `inroad usage` and the dashboard show its calls and tokens by provider but no quota gauge, and the budget counts Inroad's own daily calls. If the log says the model is unavailable for your account or region, pick another provider in OpenCode or set `brain.model`; Inroad never falls back to Claude or Codex on its own.

**Discovery finds nothing** — Confirm signals first (`inroad signals --confirm free`); nothing is collected until you do. If you're on the free OpenStreetMap source, it only covers mapped trades and is thin for service-area businesses — `inroad discover --providers` shows the alternatives.

**Overpass is throttling** — It's free volunteer infrastructure. Inroad walks three mirrors before giving up. Wait a few minutes, or use a paid provider for bulk work.

**Emails land in spam** — Almost always the domain, not the copy. Check SPF/DKIM/DMARC, confirm warmup ran ([TrulyInbox](https://trulyinbox.com/?via=inroad) shows the inbox rate; `inroad warmup` reads it once connected), halve your volume.

**Inroad does nothing during the day** — Check `quiet_hours` and whether it hit `max_daily_claude_percent`. `inroad status` shows current state; the `actions` table logs every decision.

**How do I stop it right now?** — `Ctrl+C` in the terminal running `inroad dashboard` or `inroad run` stops that process. If it was started in the background, end the process listening on port 5555 (PowerShell: `Get-NetTCPConnection -LocalPort 5555 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess }`). `inroad sending pause` stops outbound email while leaving the loop running. State is in SQLite, so it resumes cleanly.

**Where does my data live?** — All local: `data/inroad.db`, `.env`, `inroad.yaml`. Nothing goes anywhere except the APIs you configured.
