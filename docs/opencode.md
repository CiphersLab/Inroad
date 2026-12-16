# OpenCode

Inroad's MCP server works in [OpenCode](https://opencode.ai) the way it does in
Claude Code and Codex: the agent can read everything, draft, plan and explain,
and approving, sending and resuming stay your clicks in the dashboard.

## Connect

```bash
inroad connect              # finds OpenCode alongside the other agents
inroad connect opencode     # just OpenCode
inroad mcp install opencode # the same, without the other agents
```

The command shows the entry first, backs the file up, applies it on your yes,
re-reads the file and checks that nothing else moved. Undo with
`inroad connect opencode --remove` (or `inroad mcp uninstall opencode`).

Nothing in the entry holds a key or a token: it is the command Inroad runs
and the folder it lives in (`INROAD_HOME`).

## Where the entry goes

OpenCode keeps one config per folder and reads the first of these that exists:

```text
$OPENCODE_CONFIG_DIR/opencode.json     # or opencode.jsonc
$XDG_CONFIG_HOME/opencode/opencode.json
~/.config/opencode/opencode.json       # macOS, Linux and Windows
```

`inroad mcp install --print` shows the block to add by hand. On OpenCode 2 it
is nested under `mcp.servers`:

```jsonc
{
  "mcp": {
    "servers": {
      "inroad": {
        "type": "local",
        "command": ["/path/to/python", "-P", "-m", "inroad", "mcp"],
        "environment": { "INROAD_HOME": "/path/to/inroad" }
      }
    }
  }
}
```

OpenCode 1 kept servers straight under `mcp` (`"mcp": { "inroad": { ... } }`).
Inroad writes whichever shape the file already uses, then follows the
installed CLI's major version, and only then defaults to 2. Both are recognised
on remove, so an upgrade does not leave a stray entry behind.

Because the file is usually JSONC, Inroad edits it by splicing text around its
own entry: your comments, trailing commas, indentation and line endings survive.
If the file cannot be parsed confidently, nothing is written and the reason is
printed; `inroad mcp install --print` shows the block to add by hand.

## What to expect

- **Tools work as usual.** OpenCode calls the server as `tools.inroad.<tool>`
  through Code Mode. Asking "What needs me?" returns the same text answer.
- **Cards arrive as text.** The small cards are MCP Apps resources
  (`io.modelcontextprotocol/ui`), and OpenCode has no host for those yet. You get
  the text version plus a signed-in link.
- **The dashboard opens in your browser.** There is no side panel, so "Open
  Inroad" hands you a one-use signed-in link instead.

## Thinking with OpenCode

```yaml
brain:
  provider: opencode
  model: ""                      # empty = the model OpenCode picks
  # model: anthropic/claude-sonnet-5-5#high
```

`inroad setup` offers it, and `inroad status --check` proves it before a run.
Each call starts a private `opencode serve` on a loopback, ephemeral port with:

- `OPENCODE_CONFIG_DIR` pointed at a temporary folder holding one empty
  `opencode.json`, so your config, MCP servers, plugins, agents, skills and
  instruction files are never loaded;
- an empty working directory, so no `opencode.json` or `AGENTS.md` is found
  walking up from it;
- `OPENCODE_DB` pointed at a temporary database, so nothing lands in your
  session history;
- your credentials read as they are (the data folder is not redirected), never
  written.

The prompt goes in the request body, never in argv, and the endpoint is a plain
text-in/text-out generation, not a session with an agent: there are no tools for
injected text to act with. Before sending, Inroad checks the CLI's major
version, the endpoint's presence in the server's OpenAPI document, and that the
effective config has no MCP servers, plugins or instructions. A managed config
that adds any of those fails the call instead of being worked around.

Which model you get is your OpenCode's business: the providers you signed in
with, or `brain.model` as `provider/model` (optionally `#variant`). If OpenCode
can't use the chosen model, Inroad pauses with the reason OpenCode gave
(for example, a model not available in your country) rather than silently
falling back. It reports no subscription windows, so the budget gate falls back
to Inroad's own daily call limit.

OpenCode calls and tokens are recorded in the usage ledger like Claude and
Codex: `inroad usage` and the dashboard's Numbers → Model usage view list them
under OpenCode, by agent and task. The quota card shows "OpenCode Usage" with
no gauge (OpenCode publishes no subscription windows), and `inroad status`
lists OpenCode calls today alongside Claude and Codex.

## Setup help from inside OpenCode

OpenCode reads `AGENTS.md` rather than `CLAUDE.md`, and this repo keeps
`AGENTS.md` out of git (it is yours to write). To let OpenCode walk you through
setup, point it at the wizard in your project config:

```jsonc
{
  "instructions": ["CLAUDE.md"]
}
```

Then ask it "set up Inroad for me". The instructions apply to your own
sessions too, so add them only in the Inroad checkout if you would rather not
have them everywhere.
