"""Build the Inroad explainer and setup videos.

Generates two 1920x1080 videos for the README / YouTube:

  docs/videos/how-it-works.mp4
  docs/videos/how-to-setup.mp4

Pipeline per video:
  1. narration text per scene -> edge-tts (mp3 + word timings)
  2. assemble one 48 kHz stereo WAV with padding between scenes
  3. render a single HTML deck in headless Chromium (Playwright), recorded to webm
  4. trim the recording's pre-roll (detected from the black start frame), mux
     with ffmpeg into H.264 + AAC MP4
  5. write poster JPG, WebVTT captions and a plain-text script next to it

Usage:
    .venv/Scripts/python.exe scripts/videos/build_videos.py [how-it-works|how-to-setup|previews|all]
"""

from __future__ import annotations

import asyncio
import html as htmllib
import json
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import edge_tts
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(r"C:\Users\Lenovo\AppData\Local\Temp\opencode\video-work")
OUT_DIR = ROOT / "docs" / "videos"
FONT_SANS = (ROOT / "inroad" / "web" / "fonts" / "geist.woff2").as_uri()
FONT_MONO = (ROOT / "inroad" / "web" / "fonts" / "geist-mono.woff2").as_uri()
SHOTS = ROOT / "docs" / "screenshots"

VOICE = "en-US-AvaNeural"
LEAD = 0.7
TAIL = 0.75
WIDTH, HEIGHT = 1920, 1080

WORDMARK = (
    '<svg class="wordmark" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 48" role="img" aria-label="Inroad">'
    '<g fill="#FFFFFF" transform="translate(0 1) scale(0.72)">'
    '<path d="M10 8L46 8C52.6 8 58 13.4 58 20L58 44C58 50.6 52.6 56 46 56L10 56L10 48L46 48C48.2 48 50 46.2 50 44L50 20C50 17.8 48.2 16 46 16L10 16Z"/>'
    '<path d="M4 28L24 28L24 17L45 32L24 47L24 36L4 36Z"/>'
    "</g>"
    '<text x="50" y="34" font-family="Geist, Segoe UI, Arial, sans-serif" font-size="30" font-weight="650" '
    'letter-spacing="-1.2" fill="#FFFFFF">Inroad</text></svg>'
)
MARK = (
    '<svg class="mark" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 62 64" fill="currentColor" aria-hidden="true">'
    '<path d="M10 8L46 8C52.6 8 58 13.4 58 20L58 44C58 50.6 52.6 56 46 56L10 56L10 48L46 48C48.2 48 50 46.2 50 44L50 20C50 17.8 48.2 16 46 16L10 16Z"/>'
    '<path d="M4 28L24 28L24 17L45 32L24 47L24 36L4 36Z"/></svg>'
)

STAGES = ["Discover", "Signals", "Enrich", "Verify", "Write", "Approve", "Send", "Replies"]


# ─────────────────────────────────────────────────────────────────────────────
# HTML fragments
# ─────────────────────────────────────────────────────────────────────────────

def esc(s: str) -> str:
    return htmllib.escape(s, quote=True)


def rail(current: list[int]) -> str:
    """Persistent 8-step pipeline rail; 1-based current stage numbers."""
    top = max(current)
    out = ['<div class="rail">']
    for i, name in enumerate(STAGES, 1):
        cls = "now" if i in current else ("done" if i < top else "")
        out.append(f'<span class="st {cls}"><b>{i:02d}</b>{name}</span>')
    out.append("</div>")
    return "".join(out)


def term(lines: list[tuple], title: str = "Windows PowerShell", delay: str = ".35s") -> str:
    """Terminal window mock.

    Each line is one of:
      ("cmd", prompt, typed_text, at_seconds, chars_per_second)
      ("out", text, at_seconds, css_class)
    """
    out = [
        f'<div class="card term rise" style="--d:{delay}">',
        '<div class="term-bar"><span class="dot r"></span><span class="dot y"></span>'
        f'<span class="dot g"></span><span class="term-title">{esc(title)}</span></div>',
        '<div class="term-body">',
    ]
    for ln in lines:
        if ln[0] == "cmd":
            _, prompt, text, at, cps = ln
            out.append(
                '<div class="tline cmd">'
                f'<span class="prompt">{esc(prompt)}</span> '
                f'<span class="typed" data-at="{at}" data-cps="{cps}" data-text="{esc(text)}"></span>'
                "</div>"
            )
        else:
            _, text, at, cls = ln
            out.append(f'<div class="tline out {cls}" data-at="{at}">{esc(text)}</div>')
    out.append("</div></div>")
    return "".join(out)


def shot(filename: str, style: str = "") -> str:
    uri = (SHOTS / filename).as_uri()
    return (
        f'<div class="shot rise" style="--d:.4s;{style}">'
        f'<img src="{uri}" alt=""></div>'
    )


def scene_div(idx: int, chapter: str, inner: str, extra_class: str = "") -> str:
    return (
        f'<section class="scene {extra_class}" data-idx="{idx}" data-chapter="{esc(chapter)}">'
        f"{inner}</section>"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Video 1: How Inroad works
# ─────────────────────────────────────────────────────────────────────────────

def video1_scenes() -> list[dict]:
    S: list[dict] = []

    def add(chapter: str, narration: str, inner: str, **kw) -> None:
        S.append({"chapter": chapter, "narration": narration, "inner": inner, **kw})

    # 1 — Title
    add(
        "How Inroad works",
        "Inroad is an open-source outreach platform that finds companies that need what you sell, "
        "writes personal cold emails, sends them from your own mailbox, and handles the replies, all on your own machine.",
        f"""
        <div class="title-grid">
          <div style="flex:1.22;">
            <div class="kicker rise" style="--d:.05s">Open-source outreach platform</div>
            <h1 class="h1 rise" style="--d:.2s;margin-top:22px;font-size:112px">How <span class="accent">Inroad</span><br>works</h1>
            <p class="lead rise" style="--d:.45s;margin-top:34px;max-width:930px">Finds companies that need what you sell, writes each person a personal cold email, sends it from your own mailbox, and handles the replies — on your own machine.</p>
            <div class="chiprow rise" style="--d:.7s;margin-top:40px">
              <span class="chip">Runs on your machine</span>
              <span class="chip">You approve every email</span>
              <span class="chip">AGPL-3.0</span>
            </div>
          </div>
          <div class="orb" style="width:470px;height:470px;flex:none">
            <div class="ring r1"></div><div class="ring r2"></div><div class="ring r3"></div>
            <div class="mark-box">{MARK}</div>
          </div>
        </div>
        """,
        lead=0.8,
    )

    # 2 — Problem
    add(
        "The problem",
        "Most outbound tools charge per seat, per lead, and per token, keep your data in the cloud, "
        "and send whatever their AI writes. Inroad is open source, runs locally, and nothing goes out without your approval.",
        """
        <div class="col" style="justify-content:center;height:100%;gap:42px">
          <div>
            <div class="kicker rise">The problem</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:18px">Outbound tools bill you<br>on every axis.</h2>
          </div>
          <div class="row" style="gap:28px">
            <div class="card rise" style="--d:.3s;flex:1;border-color:#3A2523;background:#1B1414">
              <div class="card-label" style="color:#F08A7E">Typical outbound tool</div>
              <ul class="xlist">
                <li>Per seat, per lead, and per token</li>
                <li>Your data lives in the cloud</li>
                <li>Sends whatever the AI writes</li>
              </ul>
            </div>
            <div class="card rise" style="--d:.5s;flex:1;border-color:#24475B;background:#111E26">
              <div class="card-label" style="color:#7FB3D1">Inroad</div>
              <ul class="chk">
                <li>Open source, runs on your machine</li>
                <li>Thinks through the plan you already have</li>
                <li>Nothing goes out without your approval</li>
              </ul>
            </div>
          </div>
        </div>
        """,
    )

    # 3 — Inside your agent
    add(
        "Inside your agent",
        "It lives inside your agent: Claude Code, Claude desktop, Codex, or OpenCode. Ask, what needs me? "
        "and it answers with what needs your decision and what it did overnight. Approving and sending are always your clicks.",
        """
        <div class="row" style="align-items:center;height:100%;gap:64px">
          <div style="flex:1">
            <div class="kicker rise">Inside your agent</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:18px">Ask it:<br><span class="accent">“What needs me?”</span></h2>
            <p class="lead rise" style="--d:.4s;margin-top:28px">It answers with what needs your decision, how each campaign is doing, and what it did overnight.</p>
            <div class="agent-grid rise" style="--d:.65s">
              <span class="chip">Claude Code</span>
              <span class="chip">Claude desktop</span>
              <span class="chip">Codex</span>
              <span class="chip">OpenCode</span>
            </div>
          </div>
          <div class="card chat rise" style="--d:.5s;width:760px;flex:none">
            <div class="chat-row user"><span class="bubble user">What needs me?</span></div>
            <div class="chat-row bot"><div class="bubble bot">2 things need you · 15 emails sent · 5 waiting on you</div></div>
            <div class="chat-row bot"><div class="bubble bot">Drafted reply ready for Elena Park — waiting for your approval.</div></div>
            <div class="chat-row bot"><div class="bubble bot">2 drafts waiting in the Outbox.</div></div>
            <div class="chat-note">Approving, sending and resuming are always your clicks.</div>
          </div>
        </div>
        """,
    )

    # 4 — No model API bill
    add(
        "No model API bill",
        "And there is no model API bill. Inroad thinks through the subscription you already pay for. "
        "Finding businesses is free on OpenStreetMap, and reading websites costs nothing, because no model is called.",
        """
        <div class="row" style="align-items:center;height:100%;gap:70px">
          <div style="flex:.9">
            <div class="kicker rise">No model API bill</div>
            <div class="big-zero rise" style="--d:.12s">$0</div>
            <h3 class="h3 rise" style="--d:.3s;margin-top:6px">for the model.</h3>
            <p class="lead rise" style="--d:.45s;margin-top:22px">Inroad thinks through the Claude, Codex, or OpenCode plan you already pay for. No API key, no per-token billing.</p>
          </div>
          <div class="col" style="flex:1.1;gap:20px">
            <div class="card row rise" style="--d:.45s;align-items:center;gap:26px;padding:24px 30px">
              <div class="num-badge">1</div>
              <div><div class="row-title">Thinking</div><div class="row-sub">Your Claude Pro / Max, ChatGPT Codex or OpenCode subscription</div></div>
            </div>
            <div class="card row rise" style="--d:.6s;align-items:center;gap:26px;padding:24px 30px">
              <div class="num-badge">2</div>
              <div><div class="row-title">Finding businesses</div><div class="row-sub">$0 on OpenStreetMap. Paid sources only if you choose them</div></div>
            </div>
            <div class="card row rise" style="--d:.75s;align-items:center;gap:26px;padding:24px 30px">
              <div class="num-badge">3</div>
              <div><div class="row-title">Reading websites</div><div class="row-sub">$0 — plain HTTP reads, no model call</div></div>
            </div>
          </div>
        </div>
        """,
    )

    # 5 — Pipeline overview
    steps = [
        ("01", "Discover", "Find companies that match your customer"),
        ("02", "Signals", "Learn why they would buy"),
        ("03", "Enrich", "Find who decides"),
        ("04", "Verify", "Check the address"),
        ("05", "Write", "Draft a personal sequence"),
        ("06", "Approve", "You review every email"),
        ("07", "Send", "From your own mailbox"),
        ("08", "Replies", "Answer, honor opt-outs, book meetings"),
    ]
    cards = "".join(
        f'<div class="card step-card rise" style="--d:{0.15 + i * 0.09:.2f}s">'
        f'<div class="step-num">{n}</div><div class="row-title" style="font-size:31px">{t}</div>'
        f'<div class="row-sub" style="font-size:22px;margin-top:8px">{d}</div></div>'
        for i, (n, t, d) in enumerate(steps)
    )
    add(
        "The pipeline",
        "Here is the pipeline, end to end: find companies, learn why they would buy, find who decides, "
        "verify the address, write, approve, send, and handle replies. You can stop at any step.",
        f"""
        <div class="kicker rise">The pipeline</div>
        <h2 class="h2 rise" style="--d:.1s;margin-top:14px;font-size:58px">Eight steps, end to end.<br><span class="muted-h">Stop at any one.</span></h2>
        <div class="steps-grid">{cards}</div>
        """,
        tail=0.95,
    )

    # 6 — Discover
    add(
        "Discover",
        "Discovery is the only stage that spends money, so it estimates first, and you set a hard spend cap. "
        "Start free with OpenStreetMap. For more businesses, DataForSEO or Serper.",
        rail([1])
        + """
        <div class="row" style="align-items:center;flex:1;gap:64px">
          <div style="flex:1">
            <div class="kicker rise">01 · Discover</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:60px">Find companies that<br>match your customer.</h2>
            <p class="lead rise" style="--d:.35s;margin-top:26px">The only stage that spends money — so it shows its cost first, checks an estimate, and enforces a spend cap.</p>
            <p class="note rise" style="--d:.5s">No account needed to start. Nothing is called until you press Run.</p>
          </div>
          <div class="col" style="flex:1.05;gap:18px">
            <div class="card row rise provider" style="--d:.3s"><div><div class="row-title">OpenStreetMap</div><div class="row-sub">Default · no account</div></div><span class="price free">Free</span></div>
            <div class="card row rise provider" style="--d:.42s"><div><div class="row-title">DataForSEO Business Listings</div><div class="row-sub">Local trades, clinics, contractors</div></div><span class="price">~$0.37 / 1,000</span></div>
            <div class="card row rise provider" style="--d:.54s"><div><div class="row-title">DataForSEO SERP &amp; Maps</div><div class="row-sub">Find businesses by rank</div></div><span class="price">per search</span></div>
            <div class="card row rise provider" style="--d:.66s"><div><div class="row-title">Serper</div><div class="row-sub">Web search discovery</div></div><span class="price">2,500 free</span></div>
          </div>
        </div>
        """,
    )

    # 7 — Signals
    sigs = [
        "No online booking", "Hiring a key role", "Tech stack detected", "Running Google ads",
        "Organic rank 11–30", "Local 3-pack", "No website at all", "Incumbent agency",
    ]
    chips = "".join(
        f'<span class="sig rise" style="--d:{0.35 + i * 0.07:.2f}s">{s}</span>' for i, s in enumerate(sigs)
    )
    add(
        "Signals",
        "Inroad reads each company's own website for buying signals you confirmed: no online booking, "
        "a role they are hiring for, or their tech stack. Inroad proposes. You decide.",
        rail([2])
        + f"""
        <div class="row" style="align-items:center;flex:1;gap:64px">
          <div style="flex:1">
            <div class="kicker rise">02 · Signals</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:60px">Inroad proposes.<br><span class="accent">You confirm.</span></h2>
            <p class="lead rise" style="--d:.35s;margin-top:26px">Nothing is collected until you say yes — so every prospect list is explainable, and spend stays intentional.</p>
            <p class="note rise" style="--d:.5s">29 signals in the catalog. 26 cost nothing; 3 paid rank signals stay off until chosen.</p>
          </div>
          <div style="flex:1.08"><div class="sig-grid">{chips}</div></div>
        </div>
        """,
    )

    # 8 — Enrich + Verify
    add(
        "Enrich & verify",
        "Then it finds the owner or manager named on the company's pages, learns the company's email pattern, "
        "and verifies one address. Only deliverable addresses are ever emailed.",
        rail([3, 4])
        + """
        <div class="row" style="flex:1;gap:28px;align-items:stretch">
          <div class="card rise" style="--d:.25s;flex:1;display:flex;flex-direction:column;gap:22px">
            <div class="kicker small">03 · Enrich</div>
            <h3 class="h3">Find who decides.</h3>
            <p class="card-p">The owner or manager named on the company's own pages. Two people per company at most.</p>
            <div class="person">
              <div class="avatar">EP</div>
              <div><div class="row-title">Elena Park</div><div class="row-sub">Owner · Harbor Dental Studio</div></div>
              <span class="tag ok">Decision maker</span>
            </div>
            <div class="person">
              <div class="avatar alt">JM</div>
              <div><div class="row-title">Jordan Mills</div><div class="row-sub">General Manager · Highline Roofing</div></div>
              <span class="tag">Owner / manager</span>
            </div>
          </div>
          <div class="card rise" style="--d:.45s;flex:1;display:flex;flex-direction:column;gap:22px">
            <div class="kicker small">04 · Verify</div>
            <h3 class="h3">Check the address.</h3>
            <p class="card-p">Learn the company's email pattern from published addresses, then verify one candidate.</p>
            <div class="pattern mono">first.last<span class="accent">@</span>company.com</div>
            <div class="badges">
              <span class="tag ok">verified</span>
              <span class="tag warn">risky</span>
              <span class="tag">guess</span>
              <span class="tag bad">invalid</span>
            </div>
            <p class="note" style="margin-top:4px">Only deliverable addresses are ever sent to.</p>
          </div>
        </div>
        """,
    )

    # 9 — Write
    add(
        "Write",
        "The writer drafts a short, personal sequence for each person: one real observation about their business, "
        "what it costs them, and one free, useful fix. No generic templates.",
        rail([5])
        + """
        <div class="row" style="flex:1;gap:56px;align-items:center">
          <div style="flex:1">
            <div class="kicker rise">05 · Write</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:58px">A short, personal<br>sequence for each person.</h2>
            <div class="col" style="gap:16px;margin-top:30px">
              <div class="check-row rise" style="--d:.32s"><span class="tick">✓</span>One real observation from their site</div>
              <div class="check-row rise" style="--d:.44s"><span class="tick">✓</span>What that costs their business</div>
              <div class="check-row rise" style="--d:.56s"><span class="tick">✓</span>One free, useful fix — the offer</div>
            </div>
            <p class="note rise" style="--d:.7s">60 words or fewer · strict ban on AI-sounding phrases</p>
          </div>
          <div class="card email-card rise" style="--d:.4s;flex:1.05">
            <div class="email-meta">
              <span><span class="muted">To</span>&nbsp; Elena Park · Harbor Dental Studio</span>
              <span class="tag">Draft</span>
            </div>
            <div class="email-subject">No online booking?</div>
            <p class="email-body">Hi Elena,</p>
            <p class="email-body">I noticed Harbor Dental Studio's site doesn't offer online booking — so after-hours visitors have to call during office hours.</p>
            <p class="email-body">Want me to put together a free mockup of your homepage with booking added?</p>
            <div class="email-foot">Observation → cost → one free offer</div>
          </div>
        </div>
        """,
    )

    # 10 — Approve & Send
    add(
        "Approve & send",
        "Every email waits in the Outbox for your approval. A pre-send check catches unfilled tags, banned phrases, "
        "and bad addresses. Then Inroad sends from your own mailbox, inside your daily limit and office hours.",
        rail([6, 7])
        + f"""
        <div class="row" style="flex:1;gap:52px;align-items:center">
          <div style="flex:1">
            <div class="kicker rise">06 · Approve &amp; send</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:58px">Nothing sends<br>without you.</h2>
            <div class="col" style="gap:14px;margin-top:28px">
              <div class="check-row rise" style="--d:.3s"><span class="tick">✓</span>Every email waits in the Outbox</div>
              <div class="check-row rise" style="--d:.42s"><span class="tick">✓</span>Pre-send check: tags, banned phrases, links, addresses</div>
              <div class="check-row rise" style="--d:.54s"><span class="tick">✓</span>Daily limit and office hours enforced</div>
              <div class="check-row rise" style="--d:.66s"><span class="tick">✓</span>Gmail, Microsoft 365, SMTP or Resend</div>
            </div>
          </div>
          {shot("outbound-dark.png", "width:880px;flex:none;height:820px")}
        </div>
        """,
    )

    # 11 — Replies
    add(
        "Replies",
        "Replies are read automatically. Inroad drafts an answer, sets auto-replies aside, honors opt-outs, "
        "stops sequences on a reply, and flags bounces. Anything it should not answer alone comes to you.",
        rail([8])
        + """
        <div class="row" style="flex:1;gap:56px;align-items:center">
          <div style="flex:1">
            <div class="kicker rise">08 · Replies</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:58px">Replies handled.<br>You stay in the loop.</h2>
            <p class="lead rise" style="--d:.35s;margin-top:26px">Auto-replies set aside, opt-outs honored at once, bounces flagged and bad addresses retired. Anything it shouldn't answer alone comes to you.</p>
          </div>
          <div class="card reply-card rise" style="--d:.4s;flex:1">
            <div class="chat-row user"><span class="bubble user">Sounds interesting — can you send the mockup?</span></div>
            <div class="reply-row rise" style="--d:.65s"><span class="tag ok">Drafted answer</span>ready for your approval</div>
            <div class="reply-row rise" style="--d:.8s"><span class="tag ok">Opt-out</span>honored immediately, never emailed again</div>
            <div class="reply-row rise" style="--d:.95s"><span class="tag ok">Stop on reply</span>follow-ups cancelled automatically</div>
            <div class="reply-row rise" style="--d:1.1s"><span class="tag warn">Needs you</span>handed over with full context</div>
          </div>
        </div>
        """,
    )

    # 12 — Outro
    add(
        "Get started",
        "Everything is visible in the local dashboard: what needs you, campaigns, people, and numbers. "
        "Inroad is open source on GitHub at CiphersLab slash Inroad. Clone it, star it, and start finding your next customers.",
        f"""
        <div class="col" style="align-items:center;justify-content:center;height:100%;text-align:center;gap:26px">
          <div class="mark-box small rise" style="--d:.05s">{MARK}</div>
          <h2 class="h2 rise" style="--d:.2s;font-size:74px">Start finding your<br>next customers.</h2>
          <p class="lead rise" style="--d:.4s;max-width:1050px">Open source. Runs on your machine. Nothing sends without you.</p>
          <div class="gh-card rise" style="--d:.6s">
            <span class="gh-label">GitHub</span>
            <span class="gh-url">github.com/CiphersLab/Inroad</span>
            <span class="gh-star">★ Star the repo</span>
          </div>
          <div class="chiprow rise" style="--d:.78s">
            <span class="chip">AGPL-3.0</span><span class="chip">Claude Code · Codex · OpenCode</span><span class="chip">Windows · macOS · Linux</span>
          </div>
        </div>
        """,
        lead=0.8,
        tail=1.4,
    )

    return S


# ─────────────────────────────────────────────────────────────────────────────
# Video 2: How to set up Inroad (Windows)
# ─────────────────────────────────────────────────────────────────────────────

def video2_scenes() -> list[dict]:
    S: list[dict] = []

    def add(chapter: str, narration: str, inner: str, **kw) -> None:
        S.append({"chapter": chapter, "narration": narration, "inner": inner, **kw})

    P = r"PS D:\Development\Inroad>"
    PV = r"(.venv) PS D:\Development\Inroad>"
    PP = r"PS D:\Development\product>"

    # 1 — Title
    add(
        "How to set up Inroad",
        "Here is how to set up Inroad on Windows in about five minutes. You will install it, add your keys, "
        "train it on your product, and start it from your own terminal.",
        f"""
        <div class="title-grid">
          <div style="flex:1.2;">
            <div class="kicker rise" style="--d:.05s">Setup guide · Windows PowerShell</div>
            <h1 class="h1 rise" style="--d:.2s;margin-top:22px;font-size:110px">Setting up <span class="accent">Inroad</span></h1>
            <p class="lead rise" style="--d:.45s;margin-top:34px;max-width:960px">Install it, add your keys, train it on your website, and start finding prospects — from a normal PowerShell window.</p>
            <div class="chiprow rise" style="--d:.7s;margin-top:40px">
              <span class="chip">Python 3.11+</span><span class="chip">About 3 minutes</span><span class="chip">Runs locally</span>
            </div>
          </div>
          <div class="orb" style="width:470px;height:470px;flex:none">
            <div class="ring r1"></div><div class="ring r2"></div><div class="ring r3"></div>
            <div class="mark-box">{MARK}</div>
          </div>
        </div>
        """,
        lead=0.8,
    )

    # 2 — Requirements
    reqs = [
        ("Python 3.11 or newer", "Check with <span class='mono accent'>python --version</span>"),
        ("An agent, signed in", "Claude Code, Codex, or OpenCode"),
        ("A sending mailbox", "Gmail, Microsoft 365, SMTP, or Resend"),
        ("An address checker", "Recommended: Reoon's free tier, 600 checks / month"),
    ]
    cards = "".join(
        f'<div class="card rise" style="--d:{0.25 + i * 0.12:.2f}s;display:flex;gap:22px;align-items:flex-start">'
        f'<div class="num-badge green">{i + 1}</div>'
        f'<div><div class="row-title" style="font-size:30px">{t}</div>'
        f'<div class="row-sub" style="font-size:22px;margin-top:8px">{d}</div></div></div>'
        for i, (t, d) in enumerate(reqs)
    )
    add(
        "Before you start",
        "Before you start, you need Python 3.11 or newer, an agent signed in — Claude Code, Codex, or OpenCode — "
        "and a mailbox to send from: Gmail, Microsoft 365, SMTP, or Resend. An address-checker key, like Reoon's free tier, is strongly recommended.",
        f"""
        <div class="kicker rise">Before you start</div>
        <h2 class="h2 rise" style="--d:.1s;margin-top:14px;font-size:62px">Four things to have ready.</h2>
        <div class="req-grid">{cards}</div>
        """,
        tail=0.95,
    )

    # 3 — Clone
    add(
        "Step 1 · Get the code",
        "First, open PowerShell in the folder where you keep your projects, clone the Inroad repository, and move into it.",
        f"""
        <div class="row" style="flex:1;gap:52px;align-items:center">
          <div class="side-text">
            <div class="kicker rise">Step 1</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:60px">Get the code.</h2>
            <p class="lead rise" style="--d:.35s;margin-top:24px">Open PowerShell in the folder where you keep your projects — in File Explorer, Shift-right-click and choose <em>Open PowerShell window here</em>.</p>
            <p class="note rise" style="--d:.55s">Everything below runs inside the Inroad folder.</p>
          </div>
          {term([
              ("cmd", PP, "git clone https://github.com/CiphersLab/Inroad.git", 0.5, 30),
              ("out", "Cloning into 'Inroad'...", 2.7, "dim"),
              ("cmd", PP, "cd Inroad", 3.6, 30),
          ])}
        </div>
        """,
    )

    # 4 — Install
    add(
        "Step 2 · Create the environment",
        "Next, create a virtual environment and activate it. If PowerShell blocks scripts, allow them for this window only, then activate again. "
        "Install Inroad, and install the Chromium browser Playwright needs.",
        f"""
        <div class="row" style="flex:1;gap:44px;align-items:center">
          <div class="side-text" style="flex:.82">
            <div class="kicker rise">Step 2</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:56px">Create the environment.</h2>
            <p class="lead rise" style="--d:.32s;margin-top:20px;font-size:27px">Activate it once per terminal window — your prompt then shows <span class="mono accent">(.venv)</span>.</p>
            <div class="callout rise" style="--d:.55s">
              <div class="callout-title">PowerShell blocked scripts?</div>
              <div class="mono callout-code">Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass</div>
              <div class="callout-sub">Then run the activate line again. In cmd use <span class="mono">.venv\\Scripts\\activate.bat</span>.</div>
            </div>
          </div>
          {term([
              ("cmd", P, "python -m venv .venv", 0.5, 36),
              ("cmd", P, ".\\.venv\\Scripts\\Activate.ps1", 2.0, 36),
              ("cmd", PV, "pip install -e .", 4.2, 34),
              ("out", "Successfully installed inroad", 5.6, "ok"),
              ("cmd", PV, "python -m playwright install chromium", 6.8, 32),
          ], delay=".3s")}
        </div>
        """,
    )

    # 5 — Keys
    env_lines = [
        ("GMAIL_CLIENT_ID=", "     # Google OAuth client", "dim"),
        ("GMAIL_CLIENT_SECRET=", " # or SMTP / Microsoft 365 / Resend", "dim"),
        ("", "", ""),
        ("REOON_API_KEY=", "       # address checks, 600 free / month", "dim"),
        ("", "", ""),
        ("# Optional discovery & verification:", "", "comment"),
        ("DATAFORSEO_LOGIN=", "", "dim"),
        ("SERPER_API_KEY=", "", "dim"),
    ]
    env_html = "".join(
        f'<div class="env-line">{esc(k)}<span class="env-comment">{esc(c)}</span></div>' if k else '<div class="env-line">&nbsp;</div>'
        for k, c, _ in env_lines
    )
    add(
        "Step 3 · Add your keys",
        "Copy the example environment file and open it in Notepad. Add your email provider credentials and an address-checker key. "
        "Everything is documented inline. Keep your keys private and never commit the dot env file. If OpenCode is your brain, set the provider in your local config.",
        f"""
        <div class="row" style="flex:1;gap:48px;align-items:center">
          <div class="side-text" style="flex:.8">
            <div class="kicker rise">Step 3</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:56px">Add your keys.</h2>
            <p class="lead rise" style="--d:.32s;margin-top:20px;font-size:27px">Copy the example file, then open it in Notepad. Every variable is documented inline.</p>
            <div class="callout rise" style="--d:.55s">
              <div class="callout-title">Keep secrets out of git</div>
              <div class="callout-sub"><span class="mono">.env</span> is gitignored. Never paste keys into a chat or commit them.</div>
            </div>
            <div class="callout rise" style="--d:.7s">
              <div class="callout-title">Using OpenCode as the brain?</div>
              <div class="callout-sub">Set <span class="mono">brain.provider: opencode</span> in <span class="mono">inroad.local.yaml</span>.</div>
            </div>
          </div>
          <div class="card term rise" style="--d:.35s;flex:1.15">
            <div class="term-bar"><span class="dot r"></span><span class="dot y"></span><span class="dot g"></span>
              <span class="term-title">Notepad — .env</span></div>
            <div class="term-body env-body">{env_html}</div>
            <div class="env-foot">
              <span class="term-cmd">Copy-Item .env.example .env</span>
              <span class="term-cmd">notepad .env</span>
            </div>
          </div>
        </div>
        """,
    )

    # 6 — Train
    add(
        "Step 4 · Train on your product",
        "Now teach Inroad what you sell. Run inroad train with your company website. "
        "It crawls the site and writes your product knowledge, your ideal customer profile, and your competitive research.",
        f"""
        <div class="row" style="flex:1;gap:50px;align-items:center">
          <div class="side-text">
            <div class="kicker rise">Step 4</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:58px">Teach it your product.</h2>
            <p class="lead rise" style="--d:.32s;margin-top:22px">Point Inroad at your website. It reads the pages and learns what you sell, who buys it, and how you position it.</p>
            <div class="chiprow rise" style="--d:.55s;margin-top:26px;flex-wrap:wrap">
              <span class="chip acc">inroad.local.yaml</span>
              <span class="chip">skills/product_knowledge.md</span>
              <span class="chip">skills/competitive_intel.md</span>
            </div>
          </div>
          {term([
              ("cmd", P, "inroad train https://your-company.com", 0.5, 30),
              ("out", "Crawling website...", 2.3, "dim"),
              ("out", "Analyzing product information...", 3.6, ""),
              ("out", "Identifying ideal customer profile...", 4.9, ""),
              ("out", "Wrote inroad.local.yaml", 6.2, "ok"),
          ])}
        </div>
        """,
    )

    # 7 — Offer
    add(
        "Step 5 · Pick your offer",
        "Then open the dashboard and go to Your company, Your offer. Pick the free thing your first email will offer, "
        "and preview the sample email until it sounds like you.",
        """
        <div class="row" style="flex:1;gap:50px;align-items:center">
          <div class="side-text">
            <div class="kicker rise">Step 5</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:58px">Pick your offer.</h2>
            <p class="lead rise" style="--d:.32s;margin-top:22px">Every first email names one thing it found about the prospect, and ends with one free, useful thing as the fix.</p>
            <p class="note rise" style="--d:.55s">In the dashboard: <span class="mono accent">Your company → Your offer</span>. Preview the sample email until it sounds like you.</p>
          </div>
          <div class="card offer-card rise" style="--d:.4s;flex:1">
            <div class="card-label" style="color:#7FB3D1">Your company · Your offer</div>
            <div class="offer-title">Free homepage mockup with online booking</div>
            <div class="offer-chips">
              <span class="sig">Written plan for page one</span>
              <span class="sig">Homepage mockup</span>
              <span class="sig">Short teardown video</span>
              <span class="sig">Ad copy rewrite</span>
            </div>
            <div class="offer-actions">
              <span class="btn-ghost">Preview sample email</span>
              <span class="btn-primary">Use this offer</span>
            </div>
            <div class="note" style="margin-top:18px">Only you can change what every first email offers.</div>
          </div>
        </div>
        """,
    )

    # 8 — Signals
    sigs = ["No online booking", "Hiring a key role", "Tech stack", "Running ads", "Organic rank", "No website"]
    sig_html = "".join(f'<span class="sig rise" style="--d:{0.5 + i * 0.08:.2f}s">{s}</span>' for i, s in enumerate(sigs))
    add(
        "Step 6 · Confirm signals",
        "Next, choose your signals. Run inroad signals, confirm free. That turns on every signal that costs nothing. "
        "Paid rank signals stay off until you choose them.",
        f"""
        <div class="row" style="flex:1;gap:50px;align-items:center">
          <div class="side-text">
            <div class="kicker rise">Step 6</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:58px">Confirm your signals.</h2>
            <p class="lead rise" style="--d:.32s;margin-top:22px">Inroad proposes; you confirm. Nothing is collected until you say yes.</p>
            <div class="offer-chips" style="margin-top:26px">{sig_html}</div>
          </div>
          <div style="flex:1">
            {term([
                ("cmd", P, "inroad signals --confirm free", 0.5, 32),
                ("out", "26 signal(s) confirmed.", 2.4, "ok"),
            ])}
            <div class="callout rise" style="--d:.7s;margin-top:24px">
              <div class="callout-sub">SERP rank, Maps rank and email status are paid — off until you pick them.</div>
            </div>
          </div>
        </div>
        """,
    )

    # 9 — Discover
    add(
        "Step 7 · Find businesses",
        "Find your first businesses with inroad discover. The default OpenStreetMap source is free and needs no account. "
        "Inroad estimates cost before any paid run.",
        f"""
        <div class="row" style="flex:1;gap:50px;align-items:center">
          <div class="side-text">
            <div class="kicker rise">Step 7</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:58px">Find your first<br>businesses.</h2>
            <p class="lead rise" style="--d:.32s;margin-top:22px">The default source is free and needs no account. Every paid run shows its estimate and enforces a spend cap.</p>
          </div>
          <div style="flex:1.05">
            {term([
                ("cmd", P, "inroad discover", 0.5, 32),
                ("out", "Source: OpenStreetMap (free)", 1.9, "dim"),
                ("out", "Finding businesses matching your ICP...", 2.8, ""),
                ("out", "Done. Estimated cost: $0.00", 4.1, "ok"),
            ])}
            <div class="row rise" style="--d:.75s;gap:18px;margin-top:24px">
              <div class="card mini-card" style="flex:1"><div class="row-title" style="font-size:24px">OpenStreetMap</div><div class="row-sub">Free · default</div></div>
              <div class="card mini-card" style="flex:1"><div class="row-title" style="font-size:24px">DataForSEO · Serper</div><div class="row-sub">Optional · estimates first</div></div>
            </div>
          </div>
        </div>
        """,
    )

    # 10 — Connect
    add(
        "Step 8 · Connect your agent",
        "Connect your agent with inroad connect. It adds Inroad to Claude Code, Claude desktop, Codex, and OpenCode. "
        "Start a new agent session afterwards, and ask, what needs me?",
        f"""
        <div class="row" style="flex:1;gap:50px;align-items:center">
          <div class="side-text">
            <div class="kicker rise">Step 8</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:58px">Connect your agent.</h2>
            <p class="lead rise" style="--d:.32s;margin-top:22px">One command adds Inroad to the agents it finds. Start a new session afterwards and ask:</p>
            <div class="chat-quote rise" style="--d:.55s">“What needs me?”</div>
            <div class="chiprow rise" style="--d:.68s;margin-top:24px">
              <span class="chip">Claude Code</span><span class="chip">Claude desktop</span><span class="chip">Codex</span><span class="chip">OpenCode</span>
            </div>
          </div>
          {term([
              ("cmd", P, "inroad connect", 0.5, 32),
              ("out", "Connect Inroad to: OpenCode", 1.8, ""),
              ("out", "Added Inroad to OpenCode.", 2.9, "ok"),
              ("out", "Restart OpenCode to pick it up.", 3.9, "dim"),
          ])}
        </div>
        """,
        tail=1.0,
    )

    # 11 — Start
    add(
        "Step 9 · Start Inroad",
        "Finally, run inroad dashboard and open the private link it prints. Then run inroad run to start the heartbeat loop. "
        "Every email stops in the Outbox for your approval. To use it again later, open PowerShell in the folder, activate the environment, and run inroad dashboard. "
        "Control C stops it.",
        f"""
        <div class="row" style="flex:1;gap:44px;align-items:center">
          <div class="side-text" style="flex:.85">
            <div class="kicker rise">Step 9</div>
            <h2 class="h2 rise" style="--d:.1s;margin-top:16px;font-size:56px">Start it up.</h2>
            <p class="lead rise" style="--d:.3s;margin-top:20px;font-size:27px">Open the private dashboard link, then start the loop. Every email stops in the Outbox for your approval.</p>
            <div class="callout rise" style="--d:.55s">
              <div class="callout-title">Use it again later</div>
              <div class="callout-sub">Open PowerShell in the Inroad folder, activate <span class="mono">.venv</span>, then run <span class="mono">inroad dashboard</span>. Press <span class="mono">Ctrl+C</span> to stop it.</div>
            </div>
          </div>
          <div style="flex:1">
            {term([
                ("cmd", P, "inroad dashboard", 0.4, 34),
                ("out", "Open the private link it prints", 1.6, "dim"),
                ("cmd", P, "inroad run", 2.6, 34),
                ("out", "Inroad is online.", 3.8, "ok"),
                ("out", "5 emails waiting for your approval", 4.7, "acc-line"),
            ])}
            {shot("today-dark.png", "height:300px;margin-top:22px;--d:.85s")}
          </div>
        </div>
        """,
        tail=1.25,
    )

    # 12 — Outro
    add(
        "You're ready",
        "That is it. The full guide and every command are in the README on GitHub at CiphersLab slash Inroad. "
        "Clone it, star it, and start your first campaign.",
        f"""
        <div class="col" style="align-items:center;justify-content:center;height:100%;text-align:center;gap:26px">
          <div class="mark-box small rise" style="--d:.05s">{MARK}</div>
          <h2 class="h2 rise" style="--d:.2s;font-size:74px">That's it. <span class="accent">You're ready.</span></h2>
          <p class="lead rise" style="--d:.4s;max-width:1000px">Install, add keys, train on your product, confirm signals, discover, connect, and run.</p>
          <div class="gh-card rise" style="--d:.6s">
            <span class="gh-label">GitHub</span>
            <span class="gh-url">github.com/CiphersLab/Inroad</span>
            <span class="gh-star">★ Star the repo</span>
          </div>
          <div class="chiprow rise" style="--d:.78s">
            <span class="chip">Full guide in the README</span><span class="chip">Windows · macOS · Linux</span><span class="chip">AGPL-3.0</span>
          </div>
        </div>
        """,
        lead=0.8,
        tail=1.4,
    )

    return S


# ─────────────────────────────────────────────────────────────────────────────
# CSS + JS page
# ─────────────────────────────────────────────────────────────────────────────

BASE_CSS = """
@font-face { font-family:'Geist'; font-style:normal; font-weight:400 700; src:url('__FONT_SANS__') format('woff2'); }
@font-face { font-family:'Geist Mono'; font-style:normal; font-weight:400 500; src:url('__FONT_MONO__') format('woff2'); }
* { margin:0; padding:0; box-sizing:border-box; }
html, body { width:1920px; height:1080px; overflow:hidden; background:#000; }
body { font-family:'Geist', sans-serif; color:#E8EDF0; -webkit-font-smoothing:antialiased; }
#stage { position:absolute; inset:0; opacity:0;
  background:
    radial-gradient(1150px 720px at 84% -8%, rgba(36,75,98,.55), transparent 62%),
    radial-gradient(950px 660px at -6% 106%, rgba(23,48,62,.5), transparent 60%),
    #0A0E11; }
body.run #stage { opacity:1; }
#topbar { position:absolute; top:44px; left:88px; right:88px; display:flex; justify-content:space-between; align-items:center; z-index:40; }
.wordmark { height:40px; width:auto; display:block; }
.chap { display:flex; align-items:center; gap:22px; font-size:19px; letter-spacing:.14em; text-transform:uppercase; color:#8A96A0; font-weight:500; }
.chap b { color:#E8EDF0; font-weight:600; }
.chap .sep { width:34px; height:1.5px; background:#2F3C45; display:inline-block; }
#progress { position:absolute; left:0; right:0; bottom:0; height:6px; background:#141B20; z-index:60; }
#progress i { display:block; height:100%; width:0; background:#7FB3D1; }

.scene { position:absolute; inset:0; padding:128px 88px 74px; display:none; flex-direction:column; }
.scene.active { display:flex; animation:sceneIn .38s ease both; }

.kicker { font-size:21px; text-transform:uppercase; letter-spacing:.16em; color:#7FB3D1; font-weight:600; }
.kicker.small { font-size:18px; }
.accent { color:#7FB3D1; }
.muted-h { color:#8A96A0; }
.mono { font-family:'Geist Mono', monospace; }
.h1 { font-weight:650; letter-spacing:-.045em; line-height:1.02; }
.h2 { font-weight:650; letter-spacing:-.035em; line-height:1.08; }
.h3 { font-size:42px; font-weight:600; letter-spacing:-.02em; line-height:1.15; }
.lead { font-size:31px; line-height:1.4; color:#A3AFB7; font-weight:400; }
.note { font-size:22px; line-height:1.4; color:#8A96A0; margin-top:22px; }
.row { display:flex; }
.col { display:flex; flex-direction:column; }
.chiprow { display:flex; gap:14px; align-items:center; }
.chip { display:inline-flex; align-items:center; padding:12px 22px; border-radius:999px; border:1.5px solid #2F3C45; background:rgba(21,28,33,.75); font-size:23px; color:#D7E0E5; white-space:nowrap; }
.chip.acc { border-color:#24475B; color:#A3CBE2; background:#17303E; }
.card { background:#151C21; border:1.5px solid #243038; border-radius:26px; padding:30px 34px; box-shadow:0 26px 60px -32px rgba(0,0,0,.65); }
.card-label { font-size:19px; text-transform:uppercase; letter-spacing:.14em; font-weight:600; margin-bottom:20px; }
.row-title { font-size:29px; font-weight:600; letter-spacing:-.015em; line-height:1.25; }
.row-sub { font-size:22px; color:#A3AFB7; line-height:1.35; margin-top:4px; }
.card-p { font-size:25px; color:#A3AFB7; line-height:1.45; }

.rise { opacity:0; }
.scene.active .rise { animation:rise .72s cubic-bezier(.2,.8,.2,1) both; animation-delay:var(--d, .1s); }
@keyframes rise { from { opacity:0; transform:translateY(26px); } to { opacity:1; transform:none; } }
@keyframes sceneIn { from { opacity:0; } to { opacity:1; } }
@keyframes spinSlow { to { transform:rotate(360deg); } }
@keyframes pulse { 0%,100% { opacity:.55; transform:scale(1); } 50% { opacity:.9; transform:scale(1.03); } }
@keyframes floaty { 0%,100% { transform:translateY(0); } 50% { transform:translateY(-10px); } }
@keyframes shotZoom { from { transform:scale(1); } to { transform:scale(1.035); } }

/* Title + orb */
.title-grid { display:flex; align-items:center; gap:60px; height:100%; }
.orb { position:relative; display:flex; align-items:center; justify-content:center; }
.orb .ring { position:absolute; border-radius:50%; border:1.5px solid rgba(127,179,209,.22); }
.orb .r1 { inset:0; border-style:dashed; animation:spinSlow 60s linear infinite; }
.orb .r2 { inset:11%; border-color:rgba(127,179,209,.3); }
.orb .r3 { inset:23%; border-color:rgba(127,179,209,.38); animation:pulse 5s ease-in-out infinite; }
.orb .mark-box { position:relative; width:230px; height:230px; border-radius:58px; background:linear-gradient(150deg,#1B3A4C,#0F1D26); border:1.5px solid #2C5A73; display:flex; align-items:center; justify-content:center; box-shadow:0 30px 80px -20px rgba(0,0,0,.8); animation:floaty 7s ease-in-out infinite; }
.orb .mark-box .mark { width:130px; height:134px; color:#7FB3D1; }
.mark-box.small { width:150px; height:150px; border-radius:40px; background:linear-gradient(150deg,#1B3A4C,#0F1D26); border:1.5px solid #2C5A73; display:flex; align-items:center; justify-content:center; }
.mark-box.small .mark { width:86px; height:88px; color:#7FB3D1; }

/* Problem lists */
.xlist, .chk { list-style:none; display:flex; flex-direction:column; gap:20px; }
.xlist li, .chk li { font-size:29px; line-height:1.3; padding-left:46px; position:relative; color:#E8EDF0; }
.xlist li::before { content:'✕'; position:absolute; left:0; top:2px; color:#F08A7E; font-weight:600; font-size:26px; }
.chk li::before { content:'✓'; position:absolute; left:0; top:1px; color:#6FD19B; font-weight:600; font-size:28px; }

/* Agent chat */
.agent-grid { display:flex; gap:12px; flex-wrap:wrap; margin-top:30px; }
.chat { padding:30px 34px; }
.chat-row { display:flex; margin-bottom:16px; }
.chat-row.user { justify-content:flex-end; }
.bubble { display:inline-block; padding:16px 24px; border-radius:22px; font-size:25px; line-height:1.35; max-width:92%; }
.bubble.user { background:#7FB3D1; color:#0C1A22; font-weight:600; border-bottom-right-radius:8px; }
.bubble.bot { background:#1C252B; border:1.5px solid #243038; color:#D7E0E5; border-bottom-left-radius:8px; }
.chat-note { margin-top:14px; padding-top:18px; border-top:1.5px solid #243038; font-size:21px; color:#8A96A0; }

/* No API bill */
.big-zero { font-size:230px; font-weight:650; letter-spacing:-.06em; line-height:.92; color:#7FB3D1; margin-top:8px; }
.num-badge { width:52px; height:52px; border-radius:16px; background:#17303E; border:1.5px solid #24475B; color:#7FB3D1; display:flex; align-items:center; justify-content:center; font-weight:650; font-size:24px; flex:none; }
.num-badge.green { background:#12291D; border-color:#22523A; color:#6FD19B; }

/* Pipeline overview */
.steps-grid { display:grid; grid-template-columns:repeat(4, 1fr); gap:20px; margin-top:38px; }
.step-card { padding:26px 26px 28px; }
.step-num { font-family:'Geist Mono', monospace; color:#7FB3D1; font-size:20px; margin-bottom:14px; }
.step-card .row-title { font-size:30px !important; }
.step-card .row-sub { font-size:21px !important; margin-top:8px; }

/* Rail */
.rail { display:flex; gap:10px; margin-bottom:40px; }
.rail .st { display:inline-flex; align-items:center; gap:8px; padding:11px 19px; border:1.5px solid #243038; border-radius:999px; font-size:21px; color:#7C8890; background:rgba(21,28,33,.65); white-space:nowrap; }
.rail .st b { font-family:'Geist Mono', monospace; font-size:17px; font-weight:500; opacity:.75; }
.rail .st.done { color:#A3AFB7; border-color:#2F3C45; }
.rail .st.now { background:#7FB3D1; color:#0C1A22; border-color:#7FB3D1; font-weight:600; }
.rail .st.now b { opacity:1; }

/* Provider rows */
.provider { justify-content:space-between; align-items:center; padding:24px 30px; }
.provider .row-title { font-size:28px; }
.provider .row-sub { font-size:21px; }
.price { font-size:21px; padding:9px 18px; border-radius:999px; background:#1C252B; border:1.5px solid #2F3C45; color:#D7E0E5; white-space:nowrap; }
.price.free { color:#6FD19B; border-color:#22523A; background:#12291D; }

/* Signals grid */
.sig-grid { display:flex; flex-wrap:wrap; gap:16px; }
.sig { display:inline-flex; align-items:center; padding:16px 26px; border-radius:18px; background:#151C21; border:1.5px solid #243038; font-size:26px; color:#E8EDF0; }
.sig:nth-child(3n+1) { border-color:#2C5A73; color:#A3CBE2; background:#12222D; }

/* People + verify */
.person { display:flex; align-items:center; gap:18px; padding:18px 20px; border:1.5px solid #243038; border-radius:18px; background:#12191E; }
.person .row-title { font-size:26px; }
.person .row-sub { font-size:20px; }
.avatar { width:54px; height:54px; border-radius:50%; background:#17303E; border:1.5px solid #2C5A73; color:#7FB3D1; display:flex; align-items:center; justify-content:center; font-weight:650; font-size:20px; flex:none; }
.avatar.alt { background:#2B2112; border-color:#5B4720; color:#F0BE6A; }
.person .tag { margin-left:auto; }
.pattern { font-size:30px; padding:20px 24px; border-radius:18px; background:#0E1519; border:1.5px solid #243038; letter-spacing:-.01em; text-align:center; }
.badges { display:flex; gap:12px; flex-wrap:wrap; }
.tag { display:inline-flex; align-items:center; font-size:19px; font-weight:600; padding:7px 14px; border-radius:999px; background:#1C252B; border:1.5px solid #2F3C45; color:#A3AFB7; white-space:nowrap; }
.tag.ok { background:#12291D; border-color:#22523A; color:#6FD19B; }
.tag.warn { background:#2B2112; border-color:#5B4720; color:#F0BE6A; }
.tag.bad { background:#2E1715; border-color:#5F2A25; color:#F08A7E; }

/* Email card */
.email-card { padding:32px 36px; background:#10171C; }
.email-meta { display:flex; justify-content:space-between; align-items:center; font-size:22px; color:#D7E0E5; padding-bottom:18px; border-bottom:1.5px solid #243038; }
.muted { color:#8A96A0; }
.email-subject { font-size:30px; font-weight:600; margin:22px 0 18px; letter-spacing:-.01em; }
.email-body { font-size:25px; line-height:1.5; color:#D7E0E5; margin-bottom:14px; }
.email-foot { margin-top:20px; padding-top:18px; border-top:1.5px solid #243038; font-size:20px; color:#7FB3D1; letter-spacing:.02em; }

/* Check rows + replies */
.check-row { display:flex; align-items:flex-start; gap:14px; font-size:27px; line-height:1.35; color:#E8EDF0; }
.tick { color:#6FD19B; font-weight:700; flex:none; }
.reply-card { padding:32px 34px; display:flex; flex-direction:column; gap:0; }
.reply-card .chat-row { margin-bottom:22px; }
.reply-row { display:flex; align-items:center; gap:14px; padding:16px 0; border-top:1.5px solid #243038; font-size:24px; color:#D7E0E5; }

/* Screenshot frame */
.shot { border-radius:22px; overflow:hidden; border:1.5px solid #2F3C45; background:#151C21; box-shadow:0 34px 90px -30px rgba(0,0,0,.85); }
.shot img { width:100%; height:100%; object-fit:cover; object-position:top left; display:block; transform-origin:top left; }
.scene.active .shot img { animation:shotZoom 12s linear both; }

/* Outro GitHub card */
.gh-card { display:flex; align-items:center; gap:22px; padding:22px 30px; border-radius:24px; background:#111E26; border:1.5px solid #2C5A73; box-shadow:0 26px 70px -30px rgba(0,0,0,.8); }
.gh-label { font-size:19px; text-transform:uppercase; letter-spacing:.14em; color:#8A96A0; font-weight:600; }
.gh-url { font-family:'Geist Mono', monospace; font-size:31px; color:#E8EDF0; }
.gh-star { font-size:23px; font-weight:600; color:#0C1A22; background:#7FB3D1; padding:11px 20px; border-radius:999px; }

/* Setup-specific */
.side-text { flex:1; }
.side-text em { color:#E8EDF0; font-style:normal; }
.callout { margin-top:22px; padding:20px 24px; border-radius:18px; background:#12191E; border:1.5px solid #243038; }
.callout-title { font-size:21px; font-weight:600; color:#F0BE6A; margin-bottom:8px; }
.callout-sub { font-size:21px; line-height:1.45; color:#A3AFB7; }
.callout-code { font-size:20px; color:#E8EDF0; background:#0A0E11; border:1.5px solid #243038; border-radius:10px; padding:10px 14px; margin:6px 0 10px; word-break:break-all; }
.req-grid { display:grid; grid-template-columns:1fr 1fr; gap:22px; margin-top:42px; }
.req-grid .card { padding:30px 32px; }
.offer-card { padding:34px 36px; }
.offer-title { font-size:33px; font-weight:600; letter-spacing:-.02em; line-height:1.25; }
.offer-chips { display:flex; flex-wrap:wrap; gap:12px; margin-top:24px; }
.offer-chips .sig { font-size:22px; padding:12px 20px; border-radius:14px; }
.offer-actions { display:flex; gap:16px; margin-top:30px; }
.btn-ghost, .btn-primary { display:inline-flex; align-items:center; padding:15px 26px; border-radius:14px; font-size:23px; font-weight:600; }
.btn-ghost { border:1.5px solid #2F3C45; color:#E8EDF0; }
.btn-primary { background:#7FB3D1; color:#0C1A22; }
.chat-quote { margin-top:24px; display:inline-block; padding:16px 28px; border-radius:20px; background:#17303E; border:1.5px solid #2C5A73; color:#A3CBE2; font-size:34px; font-weight:600; }

/* Terminal */
.term { padding:0; overflow:hidden; background:#0C1216; border-color:#2F3C45; flex:1.25; min-width:0; }
.term-bar { display:flex; align-items:center; gap:10px; padding:16px 22px; background:#141C22; border-bottom:1.5px solid #243038; }
.term-bar .dot { width:14px; height:14px; border-radius:50%; display:inline-block; }
.dot.r { background:#E06B61; } .dot.y { background:#E3B341; } .dot.g { background:#4CAF7C; }
.term-title { margin-left:10px; font-size:19px; color:#8A96A0; font-family:'Geist Mono', monospace; }
.term-body { padding:26px 28px 30px; font-family:'Geist Mono', monospace; font-size:18px; line-height:1.8; min-height:300px; }
.tline { white-space:nowrap; color:#E8EDF0; }
.tline .prompt { color:#7FB3D1; }
.tline .typed { color:#F2F6F8; }
.tline .typed.typing { border-right:2.5px solid #7FB3D1; margin-right:-3px; }
.tline.out { opacity:0; transform:translateY(7px); transition:opacity .28s ease, transform .28s ease; padding-left:2px; }
.tline.out.show { opacity:1; transform:none; }
.tline.out.dim { color:#8A96A0; }
.tline.out.ok { color:#6FD19B; }
.tline.out.acc-line { color:#7FB3D1; }
.env-body { min-height:390px; font-size:19px; line-height:1.92; }
.env-line { white-space:nowrap; }
.env-comment { color:#6F7C85; }
.env-foot { display:flex; flex-direction:column; gap:8px; padding:18px 28px 22px; border-top:1.5px solid #243038; font-family:'Geist Mono', monospace; font-size:20px; color:#A3CBE2; }
.mini-card { padding:20px 24px; }
.mini-card .row-title { font-size:24px; }
.mini-card .row-sub { font-size:19px; }
"""

BASE_JS = """
const SCENES = __SCENES__;
const TOTAL = __TOTAL__;
let t0 = 0, prev = -1;
const sceneEls = Array.from(document.querySelectorAll('.scene'));
const bar = document.getElementById('bar');
const chapLabel = document.getElementById('chapLabel');
const sceneNum = document.getElementById('sceneNum');
function fmt(n) { return String(n).padStart(2, '0'); }
window.__start = function() {
  document.body.classList.add('run');
  t0 = performance.now();
  requestAnimationFrame(tick);
};
function tick(now) {
  const t = (now - t0) / 1000;
  let idx = SCENES.length - 1;
  for (let i = 0; i < SCENES.length; i++) {
    if (t < SCENES[i].start + SCENES[i].dur) { idx = i; break; }
  }
  if (idx !== prev) {
    sceneEls.forEach((el, i) => el.classList.toggle('active', i === idx));
    prev = idx;
    chapLabel.textContent = SCENES[idx].chapter || '';
    sceneNum.textContent = fmt(idx + 1);
  }
  const sc = sceneEls[idx];
  const el = Math.max(0, t - SCENES[idx].start);
  sc.querySelectorAll('[data-at]').forEach(node => {
    const at = parseFloat(node.dataset.at);
    if (node.classList.contains('typed')) {
      const full = node.dataset.text || '';
      const cps = parseFloat(node.dataset.cps || '30');
      const n = Math.max(0, Math.min(full.length, Math.floor((el - at) * cps)));
      node.textContent = n > 0 ? full.slice(0, n) : '';
      node.classList.toggle('typing', el >= at && n < full.length);
    } else {
      node.classList.toggle('show', el >= at);
    }
  });
  if (bar) bar.style.width = Math.min(100, (t / TOTAL) * 100) + '%';
  if (t < TOTAL + 2.0) requestAnimationFrame(tick);
}
"""


def build_html(title: str, scenes: list[dict], schedule: list[dict], total: float) -> str:
    css = BASE_CSS.replace("__FONT_SANS__", FONT_SANS).replace("__FONT_MONO__", FONT_MONO)
    sections = "".join(
        scene_div(i, s["chapter"], s["inner"]) for i, s in enumerate(scenes)
    )
    js = (
        BASE_JS.replace("__SCENES__", json.dumps(schedule))
        .replace("__TOTAL__", f"{total:.3f}")
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{esc(title)}</title>
<style>{css}</style></head>
<body>
<div id="stage">
  <header id="topbar">
    <div>{WORDMARK}</div>
    <div class="chap"><span id="chapLabel"></span><span class="sep"></span><span><b id="sceneNum">01</b> / {len(scenes):02d}</span></div>
  </header>
  <main id="scenes">{sections}</main>
  <footer id="progress"><i id="bar"></i></footer>
</div>
<script>{js}</script>
</body></html>"""


# ─────────────────────────────────────────────────────────────────────────────
# Audio, recording, muxing
# ─────────────────────────────────────────────────────────────────────────────

async def _tts_one(text: str, mp3: Path, sem: asyncio.Semaphore) -> list[dict]:
    async with sem:
        for attempt in range(6):
            try:
                comm = edge_tts.Communicate(text, VOICE, boundary="WordBoundary")
                words: list[dict] = []
                with open(mp3, "wb") as f:
                    async for ch in comm.stream():
                        if ch["type"] == "audio":
                            f.write(ch["data"])
                        elif ch["type"] == "WordBoundary":
                            words.append(
                                {
                                    "offset": ch["offset"] / 1e7,
                                    "duration": ch["duration"] / 1e7,
                                    "text": ch["text"],
                                }
                            )
                if mp3.exists() and mp3.stat().st_size > 1000 and words:
                    return words
            except Exception as exc:  # noqa: BLE001
                print(f"    tts retry {attempt + 1}: {exc}")
                await asyncio.sleep(2.0 + attempt * 1.5)
        raise RuntimeError(f"TTS failed for: {text[:60]}")


async def synth_all(scenes: list[dict], work: Path) -> list[list[dict]]:
    sem = asyncio.Semaphore(3)
    tasks = [
        _tts_one(s["narration"], work / f"scene_{i:02d}.mp3", sem)
        for i, s in enumerate(scenes)
    ]
    return await asyncio.gather(*tasks)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, **kw)


def ffprobe_duration(path: Path) -> float:
    out = run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)]
    )
    return float(out.stdout.decode().strip())


def ts_vtt(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def build_cues(all_words: list[list[dict]], schedule: list[dict]) -> list[tuple[float, float, str]]:
    cues: list[tuple[float, float, str]] = []
    for words, sc in zip(all_words, schedule):
        base = sc["start"] + sc["lead"]
        cur: list[dict] = []
        cur_start = 0.0

        def flush() -> None:
            nonlocal cur
            if not cur:
                return
            txt = " ".join(w["text"] for w in cur).strip()
            if txt:
                end = base + cur[-1]["offset"] + cur[-1]["duration"] + 0.08
                cues.append((cur_start, end, txt))
            cur = []

        prev_end = None
        for w in words:
            start = base + w["offset"]
            if cur and (
                len(cur) >= 7
                or len(" ".join(x["text"] for x in cur)) + len(w["text"]) > 46
                or (prev_end is not None and start - prev_end > 0.6)
            ):
                flush()
            if not cur:
                cur_start = start
            cur.append(w)
            prev_end = start + w["duration"]
            if re.search(r"[.!?]$", w["text"].strip()):
                flush()
        flush()
    return cues


def write_vtt(cues: list[tuple[float, float, str]], path: Path) -> None:
    lines = ["WEBVTT", ""]
    for a, b, text in cues:
        lines += [f"{ts_vtt(a)} --> {ts_vtt(b)}", text, ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def record_video(html_path: Path, vid_dir: Path, total: float) -> Path:
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--font-render-hinting=none"])
        context = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            record_video_dir=str(vid_dir),
            record_video_size={"width": WIDTH, "height": HEIGHT},
        )
        page = context.new_page()
        page.goto(html_path.as_uri(), wait_until="load")
        page.evaluate("document.fonts.ready.then(() => true)")
        page.wait_for_timeout(500)
        page.evaluate("window.__start()")
        page.wait_for_timeout(int((total + 2.0) * 1000))
        page.close()
        context.close()
        browser.close()
    vids = sorted(vid_dir.glob("*.webm"))
    if not vids:
        raise RuntimeError("Playwright did not produce a webm recording")
    return vids[0]


def black_end_time(video: Path) -> float:
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(video), "-vf", "blackdetect=d=0.02:pix_th=0.10",
         "-an", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    text = proc.stderr or ""
    m = re.search(r"black_start:\s*([\d.]+)\s+black_end:\s*([\d.]+)", text)
    if m:
        return float(m.group(2))
    # first black interval may be reported only with black_end
    m2 = re.search(r"black_end:\s*([\d.]+)", text)
    return float(m2.group(1)) if m2 else 0.0


def build_video(slug: str, title: str, scenes: list[dict], voice: str = VOICE) -> None:
    work = WORK / slug
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    vid_dir = work / "video"
    vid_dir.mkdir()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    print(f"[{slug}] synthesizing {len(scenes)} scenes with {voice}...")
    all_words = asyncio.run(synth_all(scenes, work))

    # Decode each mp3 to a uniform 48k stereo wav
    for i in range(len(scenes)):
        mp3 = work / f"scene_{i:02d}.mp3"
        wav = work / f"scene_{i:02d}.wav"
        run(["ffmpeg", "-y", "-v", "error", "-i", str(mp3), "-ar", "48000", "-ac", "2",
             "-acodec", "pcm_s16le", str(wav)])

    # Assemble one continuous timeline
    sr = 48000
    schedule: list[dict] = []
    audio_wav = work / "narration.wav"
    cursor = 0.0
    with wave.open(str(audio_wav), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(sr)
        for i, sc in enumerate(scenes):
            lead = float(sc.get("lead", LEAD))
            tail = float(sc.get("tail", TAIL))
            with wave.open(str(work / f"scene_{i:02d}.wav"), "rb") as inp:
                frames = inp.readframes(inp.getnframes())
                audio_dur = inp.getnframes() / sr
            start = cursor
            narration_at = start + lead
            dur = lead + audio_dur + tail
            schedule.append(
                {"start": round(start, 3), "dur": round(dur, 3),
                 "lead": round(lead, 3), "chapter": sc["chapter"]}
            )
            out.writeframes(b"\x00" * int(round(lead * sr)) * 4)
            out.writeframes(frames)
            tail_frames = int(round((dur - lead - audio_dur) * sr))
            out.writeframes(b"\x00" * tail_frames * 4)
            cursor += dur
    total = cursor

    html = build_html(title, scenes, schedule, total)
    html_path = work / "index.html"
    html_path.write_text(html, encoding="utf-8")

    print(f"[{slug}] rendering {total:.1f}s of video in headless Chromium...")
    raw = record_video(html_path, vid_dir, total)
    pre = black_end_time(raw)
    print(f"[{slug}] recorded; detected pre-roll {pre:.2f}s; muxing...")

    final = OUT_DIR / f"{slug}.mp4"
    run([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(raw),
        "-i", str(audio_wav),
        "-filter_complex", f"[0:v]trim=start={pre:.3f},setpts=PTS-STARTPTS,fps=30[v]",
        "-map", "[v]", "-map", "1:a",
        "-t", f"{total:.3f}",
        "-c:v", "libx264", "-preset", "slow", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", str(final),
    ])

    # Poster + captions + script
    poster = OUT_DIR / f"{slug}.jpg"
    run(["ffmpeg", "-y", "-v", "error", "-ss", "2.5", "-i", str(final),
         "-frames:v", "1", "-q:v", "2", str(poster)])

    cues = build_cues(all_words, schedule)
    write_vtt(cues, OUT_DIR / f"{slug}.vtt")

    md = [f"# {title} — narration script", ""]
    for i, (sc, sch) in enumerate(zip(scenes, schedule)):
        md.append(f"## {i + 1}. {sc['chapter']}  `[{ts_vtt(sch['start'])[3:8]}]`")
        md.append("")
        md.append(sc["narration"])
        md.append("")
    (OUT_DIR / f"{slug}-script.md").write_text("\n".join(md), encoding="utf-8")

    dur = ffprobe_duration(final)
    print(f"[{slug}] done -> {final} ({dur:.1f}s, {final.stat().st_size / 1e6:.1f} MB)")


PREVIEWS = {
    # slug: (label on the GIF, [(start_seconds, duration_seconds), ...])
    "how-it-works": (
        "Watch the full video  -  2m 55s",
        [(0.5, 2.2), (59.6, 1.8), (130.4, 1.8), (159.0, 2.2)],
    ),
    "how-to-setup": (
        "Watch the full video  -  2m 52s",
        [(0.5, 2.2), (10.6, 1.8), (42.8, 1.9), (159.4, 2.1)],
    ),
}


def build_preview(slug: str) -> None:
    """Make a small looping GIF preview (linked to the MP4 in the README)."""
    label, cuts = PREVIEWS[slug]
    src = OUT_DIR / f"{slug}.mp4"
    out = OUT_DIR / f"{slug}-preview.gif"
    font = "C\\:/Windows/Fonts/segoeuib.ttf"
    n = len(cuts)
    split_outs = "".join(f"[in{i}]" for i in range(n))
    parts = [f"[0:v]split={n}{split_outs}"]
    labels = []
    for i, (start, dur) in enumerate(cuts):
        parts.append(
            f"[in{i}]trim=start={start}:duration={dur},setpts=PTS-STARTPTS,"
            f"scale=720:-2,fps=10[c{i}]"
        )
        labels.append(f"[c{i}]")
    draw = (
        f"drawtext=fontfile='{font}':text='{label}':fontcolor=white:"
        f"fontsize=22:box=1:boxcolor=0x000000B0:boxborderw=10:x=22:y=h-54"
    )
    fc = (
        ";".join(parts)
        + ";"
        + "".join(labels)
        + "concat=n="
        + str(n)
        + ":v=1:a=0,"
        + draw
        + ",split[s0][s1];[s0]palettegen=max_colors=128:stats_mode=diff[p];"
        "[s1][p]paletteuse=dither=bayer:bayer_scale=4[out]"
    )
    proc = subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-i", str(src),
        "-filter_complex", fc, "-map", "[out]",
        "-loop", "0", str(out),
    ], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"preview failed: {proc.stderr[-800:]}")
    print(f"[{slug}] preview -> {out} ({out.stat().st_size / 1e6:.2f} MB)")


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else "all"
    if target in ("all", "how-it-works"):
        build_video("how-it-works", "How Inroad works", video1_scenes())
    if target in ("all", "how-to-setup"):
        build_video("how-to-setup", "How to set up Inroad on Windows", video2_scenes())
    if target in ("all", "previews", "how-it-works"):
        build_preview("how-it-works")
    if target in ("all", "previews", "how-to-setup"):
        build_preview("how-to-setup")


if __name__ == "__main__":
    main()
