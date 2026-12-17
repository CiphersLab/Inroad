<p align="center">
  <a href="https://github.com/CiphersLab/Inroad">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/brand/inroad-wordmark-white.svg">
      <img src="docs/brand/inroad-wordmark.svg" alt="Inroad" width="300">
    </picture>
  </a>
</p>

<p align="center"><strong>The open-source outreach platform that lives inside your agent, on a subscription you already pay for.</strong></p>

<p align="center">
Inroad finds companies that need what you sell, finds the person who decides, checks their email address, writes each one a personal cold email, sends it and handles the replies.
It runs on your own machine, and by default nothing goes out until you approve it.
</p>

<p align="center">
  <a href="https://github.com/CiphersLab/Inroad/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/CiphersLab/Inroad?style=flat&logo=github&label=stars&color=244b62&cacheSeconds=3600"></a>
  <a href="https://github.com/CiphersLab/Inroad/actions/workflows/tests.yml"><img alt="Tests" src="https://github.com/CiphersLab/Inroad/actions/workflows/tests.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-244b62"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-244b62?logo=python&logoColor=white">
  <a href="https://github.com/ethanplusai/sellbird"><img alt="Fork of Sellbird" src="https://img.shields.io/badge/fork%20of-Sellbird-8aa0ad"></a>
</p>

> **Inroad is a fork of [Sellbird](https://github.com/ethanplusai/sellbird) (formerly Harvey), rebranded.** Same code and history, new name. Already running Sellbird or Harvey? Your setup carries over: see [Upgrading from Sellbird](#upgrading-from-sellbird).

**Also new:** Inroad can think through **OpenCode** (`brain.provider: opencode`) and send through **Resend** (`channels.email.provider: resend`, replies read over IMAP). Both are opt-in and sit alongside the existing Claude, Codex, Gmail, Microsoft 365 and SMTP setups: see [OpenCode](docs/opencode.md) and [Resend](docs/resend.md).

## Watch

**How Inroad works** — finds companies that need what you sell, writes each person a personal cold email, sends it from your own mailbox, and handles the replies. 2:55.

<video controls preload="metadata" poster="docs/videos/how-it-works.jpg" width="100%">
  <source src="docs/videos/how-it-works.mp4" type="video/mp4">
  <a href="docs/videos/how-it-works.mp4">Watch “How Inroad works” (MP4, 2:55)</a>
</video>

**How to set up Inroad on Windows** — from a PowerShell window to your first campaign: install, keys, train, signals, discover, connect, run. 2:52.

<video controls preload="metadata" poster="docs/videos/how-to-setup.jpg" width="100%">
  <source src="docs/videos/how-to-setup.mp4" type="video/mp4">
  <a href="docs/videos/how-to-setup.mp4">Watch “How to set up Inroad on Windows” (MP4, 2:52)</a>
</video>

Narration scripts and captions are in [`docs/videos/`](docs/videos/) (`*-script.md`, `*.vtt`).

## Inside your agent

Inroad lives where you already work: Claude Code, Claude desktop, Codex and OpenCode. Run `inroad connect` once (or press **Connect** in the dashboard), then ask your agent **"What needs me?"** or **"What did you do overnight?"**. It answers with a card in the chat: what Inroad did, what waits for your OK, how each campaign is doing. One click opens the full app beside the chat, already signed in. (In OpenCode the same answers arrive as text, and the app opens in your browser instead of a side panel.)

Your agent can read everything, draft, plan and explain. Approving, sending, buying and resuming are always your clicks, in the app. Your agent gets its own key with limited reach, never your dashboard token, and Set up, Your agent logs every call it makes and has a switch that cuts it off. More: [Inroad inside your agent app](docs/agent-app.md).

## The app

Today, Outbound, Calendar and Numbers each open with one sentence on where things stand. A dock at the bottom holds six places: **Today** (what your agent did and what only you can decide), **Outbound** (drafts waiting for you, replies, campaigns, finding businesses, signals, social), **Inbound** (leads from your site's forms, texts, mentions), **People** (and companies), **Calendar** (week and month, with meetings and scheduled sends) and **Numbers** (charts over time and a found-to-meeting funnel), plus **Set up**. It fits a phone and the narrow side panel of an agent app the same way.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/today-dark.png">
  <img alt="Inroad's Today page: 2 things need you, 10 people found (+3 this week), 15 emails sent, 2 conversations, 5 waiting on you, and what needs you" src="docs/screenshots/today-light.png">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/outbound-dark.png">
  <img alt="The Outbound page: 4 drafts waiting, and the first opens with why Elena Park was picked, the email, and Approve, which only you can press" src="docs/screenshots/outbound-light.png">
</picture>

<sub>The demo data is invented: "Bookwell" selling online booking to roofers, dental practices and HVAC shops, on `.example` and `.test` domains.</sub>

## What it does

Inroad is a pipeline you can run end to end, or stop at any step.

| | What happens | More |
|---|---|---|
| **Find companies** | Searches for businesses that match your customer: free on OpenStreetMap, or on a paid source you pick. Every paid search shows its cost before it runs. | [Discovery](docs/signals-and-pipeline.md#1-discover--who-exists) |
| **Learn why they'd buy** | Reads each company's own website for the buying signals you confirmed, like no online booking, ads running or a role they're hiring for. No model calls, no cost. | [Signals](docs/signals-and-pipeline.md) |
| **Find who decides** | Finds the owner or manager named on the company's own pages, two people per company at most. | [Enrich](docs/signals-and-pipeline.md#3-enrich--who-decides) |
| **Check the address** | Learns the company's email pattern and verifies one address. Every address is marked verified, risky, guess or invalid, and only deliverable ones are ever sent to. | [Verify](docs/signals-and-pipeline.md#4-verify--can-you-reach-them) |
| **Write and send** | Writes a short sequence for each person from what it found, then sends from your Gmail, Microsoft 365, SMTP or Resend mailbox inside your daily limit and their office hours. | [Sending](docs/approval-and-sending.md) |
| **Handle replies** | Reads every reply, drafts an answer, sets auto-replies aside, honours opt-outs at once, and hands you anything it shouldn't answer alone. | [Dashboard](docs/dashboard.md) |

Only want the list? Stop after verifying and run `inroad export` for a sequencer-ready CSV of everything it found.

Sending goes through a mailbox you own: Gmail / Google Workspace, Microsoft 365, any SMTP + IMAP mailbox, or **Resend** for a domain you verify with them (Resend sends; replies are read from your mailbox over IMAP). Instantly remains supported as the legacy platform. Nothing switches provider on its own: you choose `channels.email.provider`.

```
$ inroad run

============================================================
Inroad is online.
============================================================
Checking pipeline state...
Decision: write_campaign (3 new prospects with no drafts)
  handler   → Elena Park, Harbor Dental Studio     interested, answer drafted
  handler   → Priya Nair, Highline Roofing         objection, answer drafted
  writer    → 2-email sequence: Phoenix HVAC hiring a dispatcher
  outbox    → 5 emails waiting for your approval
Cycle complete. Sleeping for 15 minutes.
```

## No model API bill

Inroad thinks through the Claude Code CLI on your Claude Pro or Max plan, or through Codex on a ChatGPT plan. There's no API key and no per-token billing, and Inroad throttles itself to leave room for your own work. It can also think through OpenCode (`brain.provider: opencode`), which uses whatever provider that install is signed in to: a subscription there still means no API bill, an API key there means you pay that provider directly. Inroad never adds a key of its own.

| | |
|---|---|
| Claude Pro or Max, or a ChatGPT plan with Codex | the subscription you already have |
| OpenCode (optional) | whatever provider your OpenCode uses; a subscription there costs nothing extra |
| Finding businesses | **$0** on the default source, or about $0.37 per 1,000 on the cheapest paid one |
| Reading their websites | **$0**: three HTTP requests each, no model call |
| Writing and sending | your subscription and a mailbox (Google Workspace from about $7 a month, or Resend's free tier) |
| Prospecting tools | **None.** No Apollo, ZoomInfo, Clearbit or Clay. |

How the loop, the budget and the isolation work: [How Inroad works](docs/how-it-works.md).

## Quick start

You need:

- **Python 3.11 or newer.** macOS ships 3.9, so run `brew install python@3.13` first if `python3 --version` says so.
- **Claude Pro or Max** with the CLI signed in (`claude login`), a **ChatGPT plan with the Codex CLI** ([Codex setup](docs/codex.md)), or **OpenCode** signed in to a provider ([OpenCode](docs/opencode.md)).
- **A mailbox to send from**, ideally Google Workspace on a separate sending domain. [Microsoft 365](docs/microsoft365.md), SMTP and [Resend](docs/resend.md) work too. Resend sends for your verified domain; replies are read from your mailbox over IMAP, and `inroad resend test` checks the key, domain and IMAP in one go.
- **Warmup on that mailbox.** We recommend [TrulyInbox](https://trulyinbox.com/?via=inroad): it warms a new mailbox before cold email and keeps it out of spam after, and Inroad reads its inbox rate to tell you when you're ready.
- **An address checker.** Without one, found addresses are guesses and are never sent. We recommend [Reoon](https://www.reoon.com/email-verifier/) for its free tier (600 checks a month), and [ZeroBounce](https://www.zerobounce.net/members/signup) as well if you write to Microsoft 365 or Google Workspace domains.

Finding businesses and people is free: businesses come from OpenStreetMap, people from each company's own site. When that runs thin, we recommend [DataForSEO](https://app.dataforseo.com/register) for more businesses (about $0.37 per 1,000, $1 free to try) and [Hunter](https://hunter.io/users/sign_up) for the right person at each (25 searches a month free). `inroad recommended` lists the one service we recommend for each job, and why.

### Let Claude set it up

```bash
git clone https://github.com/CiphersLab/Inroad.git
cd inroad
claude
```

Then say **"set up Inroad for me"**. The repo's `CLAUDE.md` turns Claude Code into the setup guide: it checks where you are, installs what's missing, asks what it needs and trains Inroad on your product.

### Run it with OpenCode

OpenCode can set Inroad up, drive it as an agent app, and think for it. Start by letting it do the setup:

```bash
git clone https://github.com/CiphersLab/Inroad.git
cd inroad
opencode
```

Ask **"Read CLAUDE.md and set up Inroad for me"** (or add `"instructions": ["CLAUDE.md"]` to your OpenCode config so every session has the wizard). It installs what's missing, asks what it needs and trains Inroad on your product.

Once `inroad` is installed, register it with OpenCode and start a new session:

```bash
inroad connect opencode     # or: inroad connect  (adds every agent it finds)
opencode
```

Then ask **"What needs me?"** or **"Open Inroad"**. The tools are the same as in Claude Code; the small cards arrive as text and the dashboard opens in your browser, because OpenCode has no MCP-Apps side panel.

To make OpenCode the brain too, so Inroad's own calls run through it:

```yaml
# inroad.yaml (or inroad.local.yaml, which wins)
brain:
  provider: opencode
  model: ""                     # empty = the model OpenCode picks
  # model: anthropic/claude-sonnet-5-5#high
```

OpenCode must be signed in to a provider (`opencode auth login`). `inroad status --check` proves the CLI, the private loopback server and the generate endpoint before a run, and `inroad usage` labels its calls "OpenCode". More: [OpenCode](docs/opencode.md).

### Or do it yourself

#### macOS and Linux

```bash
# 1. Install. Use python3.13, not python3: on macOS bare python3 is 3.9.
python3.13 -m venv .venv && source .venv/bin/activate && pip install -e .
python -m playwright install chromium

# 2. Add credentials. Every variable is documented inline.
cp .env.example .env && $EDITOR .env

# 3. Learn your product from your website (writes inroad.local.yaml).
inroad train https://your-company.com

# 4. Confirm what makes a good prospect.
inroad signals --confirm free

# 5. Find businesses. The default source is free and needs no account.
inroad discover

# 6. Open the dashboard and start the loop.
inroad dashboard          # prints a private link to http://127.0.0.1:5555
inroad run
```

#### Windows

Open **PowerShell** (or Command Prompt) in the Inroad folder — in File Explorer, Shift-right-click the folder and choose *Open PowerShell window here* (or type `cd D:\path\to\Inroad`). Run:

```powershell
# 1. Install (first time only).
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
python -m playwright install chromium

# 2. Add credentials. Every variable is documented inline.
Copy-Item .env.example .env
notepad .env

# 3–6. Same commands as above (train, signals, discover, dashboard, run).
```

- **If PowerShell says "running scripts is disabled on this system"**, allow scripts for this window only, then activate again:
  ```powershell
  Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
  .\.venv\Scripts\Activate.ps1
  ```
  Or in **Command Prompt (cmd)** use `.venv\Scripts\activate.bat` instead of the `.ps1` line (and `copy .env.example .env` in step 2). Never double-click `Activate.ps1`: Windows will ask how to open it.
- **No activation?** You can always run `.\.venv\Scripts\inroad.exe <command>` directly from the Inroad folder.
- Once activated, your prompt shows `(.venv)`. If `inroad` still says "not recognized", the environment isn't active or you're in a different folder.

### Running Inroad again later

You only install once. For every new terminal window: open it in the Inroad folder, activate the environment, then run a command.

```powershell
cd D:\path\to\Inroad
.\.venv\Scripts\Activate.ps1     # cmd: .venv\Scripts\activate.bat
inroad status
```

| Want to... | Command |
|---|---|
| Open the web app | `inroad dashboard` — leave the window open and click the private link it prints |
| Start the automatic loop | `inroad run` — leave the window open; Ctrl+C stops it |
| See where things stand | `inroad status` |
| Stop the dashboard | press Ctrl+C in its window, or close that window |
| See every command | `inroad --help` |

On Linux you can also [run it with Docker](docs/docker.md).

### Connect your agent

```bash
inroad connect
```

It finds Claude Code, Claude desktop, Codex and OpenCode on your machine, shows the line it will add to each, and adds them all on one yes. Then ask your agent "Open Inroad" or "What needs me?":

- **Claude Code**, **Codex** (the CLI and the app) and **OpenCode**: start a new session.
- **Claude desktop**: quit it completely and open it again. It can open the dashboard in its side panel and show cards in the chat.

Or click **Connect** in the dashboard, under Set up, Your agent: one row per agent, with Connect, Reconnect (when Inroad has moved) or Remove. It works on macOS and Windows, including the Microsoft Store build of Claude desktop.

`inroad connect claude-desktop` (or `claude`, `codex`, `opencode`) does just one. `inroad connect --remove` takes Inroad out again. Nothing goes into those configs but the command and Inroad's folder: no key, no token.

In OpenCode the tools work the same way, but the small cards arrive as text and the dashboard opens in your browser rather than a side panel: OpenCode has no MCP-Apps host. See [OpenCode](docs/opencode.md).

ChatGPT and claude.ai in a browser connect from their own servers, so they can't reach Inroad on your machine. On a ChatGPT plan, use Codex.

## Nothing sends without you

Every outgoing email waits in the Outbox for your approval until you turn on autopilot yourself. Before anything leaves, a pre-send check with no model involved rejects unfilled merge tags, banned phrases, overlong emails, extra links and undeliverable addresses. Autopilot still holds back any email that links to a domain that isn't yours or quotes Inroad's own instructions. `inroad sending pause` stops everything at once.

Details: [Approval and sending](docs/approval-and-sending.md) and [Legal and deliverability](docs/deliverability.md).

## Upgrading to 0.5

```bash
git pull
pip install -e .
inroad connect        # once: adds Inroad to Claude Code, Claude desktop, Codex and OpenCode
inroad dashboard
```

Your config, data and dashboard sign-in carry over, and nothing needs editing. If you added Inroad to an agent by hand before, `inroad connect` shows the change and replaces that entry on your yes, keeping a copy of each settings file. OpenCode and Resend are opt-in: set `brain.provider: opencode` or `channels.email.provider: resend` when you want them. The [changelog](CHANGELOG.md) has the full list, under "Upgrading from 0.3 and 0.4".

## Upgrading from Sellbird

Sellbird is now Inroad. Your configuration, data and dashboard sign-in carry over:

```bash
git pull
pip install -e .
inroad connect        # replaces an old sellbird MCP entry with inroad
inroad dashboard
```

- The first command moves `sellbird.local.yaml`/`sellbird.yaml` to `inroad.*`, and `data/sellbird.db` (with its `-wal`/`-shm` files) and log to `data/inroad.*`. A file is renamed only when nothing exists under the new name; a conflict is reported and left for you. Nothing is overwritten or deleted.
- `SELLBIRD_*` environment variables still work when the `INROAD_*` one isn't set; rename them when convenient.
- The `sellbird` command and `python -m sellbird` still work for now and say they moved; use `inroad` from here on.
- Your coding-agent config: `inroad connect` shows the change, replaces the old `sellbird` server entry, and keeps a backup of the file.
- A per-user home folder (`~/.local/share/sellbird`, `%APPDATA%\sellbird`, `~/Library/Application Support/sellbird`) is used in place until you move it; the files inside are renamed to the new names on the first command.
- Docker: the service is now `inroad`. Run `docker compose down`, `git pull`, `docker compose build`, then `docker compose up -d`. `SELLBIRD_UID`/`SELLBIRD_GID` are still read.

## Upgrading from Harvey

Harvey became Sellbird in 0.4.0, and Sellbird is now Inroad. An install from either name carries over:

```bash
git pull
pip install -e .        # once, to get the new `inroad` command
inroad dashboard
```

- On first run Inroad renames `harvey.local.yaml` to `inroad.local.yaml` and `data/harvey.db` (and its log) to `data/inroad.*`. It never overwrites a file that already exists under the new name, and waits if a Harvey process is still running from the folder. Stop that first.
- `HARVEY_*` environment variables still work when the `INROAD_*` one isn't set; rename them when convenient.
- The `harvey` command and `python -m harvey` still work for now and say they moved. They will be removed in a later release.
- If you edited the tracked `harvey.yaml` directly, `git pull` stops with "your local changes would be overwritten". Run `git stash`, `git pull`, then `git stash pop`. Git carries your edits into `inroad.yaml`. If it reports a conflict there, keep your lines, delete the conflict markers, and run `git stash drop`. Better still, put your settings in `inroad.local.yaml`, which git never touches.
- Docker: the service is now `inroad`. Run `docker compose down`, `git pull`, `docker compose build`, then `docker compose up -d`. `HARVEY_UID`/`HARVEY_GID` are still read.

Links to `github.com/ethanplusai/harvey` keep working: GitHub redirects them to the original Sellbird repository.

## Where your files live

Your config, knowledge and data live in one home folder. Which one, first match wins:

1. `INROAD_HOME`, if you set it (the Docker image sets it to `/app`).
2. A checkout: the checkout folder itself, as before.
3. Otherwise, for an installed package (`pip` or `pipx`), your user data folder:

| | Home folder |
|---|---|
| macOS | `~/Library/Application Support/inroad` |
| Windows | `%APPDATA%\inroad` |
| Linux | `~/.local/share/inroad` (or `$XDG_DATA_HOME/inroad`) |

Inside it are `inroad.yaml` (and `inroad.local.yaml` once you train), `.env`,
`prompts/` and `skills/`, all yours to edit. An installed package copies the defaults in on
first run and never overwrites them, so your edits survive upgrades. `data/` holds the
database, the logs and the dashboard token.

## Documentation

| Guide | What's in it |
|---|---|
| [How Inroad works](docs/how-it-works.md) | The heartbeat loop, the subscription budget, project structure and the ideas behind it |
| [Signals and the prospecting pipeline](docs/signals-and-pipeline.md) | The 29 signals, cohorts, and the discover, profile, enrich and verify stages |
| [Skills and sub-agents](docs/skills-and-agents.md) | The editable sales playbooks and which agent uses which |
| [Approval and sending](docs/approval-and-sending.md) | The Outbox, autopilot, office hours and email signatures |
| [The dashboard and the data](docs/dashboard.md) | Every screen, how sign-in works, and how the data is stored |
| [Configuration and commands](docs/configuration.md) | `.env`, `inroad.yaml` and every command |
| [Extensions](docs/extensions.md) | Adding routes, heartbeat steps and commands from a separate package |
| [Using a ChatGPT plan (Codex)](docs/codex.md) | Running on Codex instead of Claude |
| [OpenCode](docs/opencode.md) | Connecting Inroad to OpenCode (V1 and V2 config), and thinking with OpenCode as the brain |
| [Inroad inside your agent app](docs/agent-app.md) | Connecting your agent, cards in the chat, and the dashboard in its side panel |
| [Inbound leads](docs/inbound-leads.md) · [Texting](docs/texting.md) · [Mentions](docs/mentions.md) · [Social](docs/social.md) · [Events](docs/events.md) | Leads from your forms, consent-first texts, brand mentions, social playbooks and webhooks |
| [Legal and deliverability](docs/deliverability.md) | The rules you're sending under, and warmup |
| [Microsoft 365](docs/microsoft365.md) · [Resend](docs/resend.md) · [Precleared](docs/precleared.md) | Provider setup guides |
| [Docker](docs/docker.md) · [Troubleshooting](docs/troubleshooting.md) · [Roadmap](docs/roadmap.md) | Running, fixing and what's next |

## Contributing

Pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first: it covers keeping real contact data out of the repo, test email and signing off your commits. There is no CLA to sign. Found a security problem? Follow [SECURITY.md](SECURITY.md) instead of opening an issue.

See [CHANGELOG.md](CHANGELOG.md) for what changed in each release.

## License

Inroad is licensed under the [GNU Affero General Public License v3.0](LICENSE). Harvey releases up to 0.3.x were released under MIT, and that code keeps its MIT notice in [NOTICE](NOTICE).

TrulyInbox links in this project are affiliate links: the maintainer may earn a commission, at no extra cost to you.
