# How to set up Inroad on Windows — narration script

## 1. How to set up Inroad  `[00:00]`

Here is how to set up Inroad on Windows in about five minutes. You will install it, add your keys, train it on your product, and start it from your own terminal.

## 2. Before you start  `[00:10]`

Before you start, you need Python 3.11 or newer, an agent signed in — Claude Code, Codex, or OpenCode — and a mailbox to send from: Gmail, Microsoft 365, SMTP, or Resend. An address-checker key, like Reoon's free tier, is strongly recommended.

## 3. Step 1 · Get the code  `[00:32]`

First, open PowerShell in the folder where you keep your projects, clone the Inroad repository, and move into it.

## 4. Step 2 · Create the environment  `[00:41]`

Next, create a virtual environment and activate it. If PowerShell blocks scripts, allow them for this window only, then activate again. Install Inroad, and install the Chromium browser Playwright needs.

## 5. Step 3 · Add your keys  `[00:56]`

Copy the example environment file and open it in Notepad. Add your email provider credentials and an address-checker key. Everything is documented inline. Keep your keys private and never commit the dot env file. If OpenCode is your brain, set the provider in your local config.

## 6. Step 4 · Train on your product  `[01:15]`

Now teach Inroad what you sell. Run inroad train with your company website. It crawls the site and writes your product knowledge, your ideal customer profile, and your competitive research.

## 7. Step 5 · Pick your offer  `[01:28]`

Then open the dashboard and go to Your company, Your offer. Pick the free thing your first email will offer, and preview the sample email until it sounds like you.

## 8. Step 6 · Confirm signals  `[01:39]`

Next, choose your signals. Run inroad signals, confirm free. That turns on every signal that costs nothing. Paid rank signals stay off until you choose them.

## 9. Step 7 · Find businesses  `[01:52]`

Find your first businesses with inroad discover. The default OpenStreetMap source is free and needs no account. Inroad estimates cost before any paid run.

## 10. Step 8 · Connect your agent  `[02:04]`

Connect your agent with inroad connect. It adds Inroad to Claude Code, Claude desktop, Codex, and OpenCode. Start a new agent session afterwards, and ask, what needs me?

## 11. Step 9 · Start Inroad  `[02:17]`

Finally, run inroad dashboard and open the private link it prints. Then run inroad run to start the heartbeat loop. Every email stops in the Outbox for your approval. To use it again later, open PowerShell in the folder, activate the environment, and run inroad dashboard. Control C stops it.

## 12. You're ready  `[02:38]`

That is it. The full guide and every command are in the README on GitHub at CiphersLab slash Inroad. Clone it, star it, and start your first campaign.
