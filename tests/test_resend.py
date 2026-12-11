"""Resend: sending through its API, replies through IMAP.

Every HTTP call runs on an httpx.MockTransport; no network and no real key.
"""

import base64
import json
import struct
import zlib
from types import SimpleNamespace

import httpx
import pytest

from sellbird.config import SignatureConfig
from sellbird.integrations import resend_mail
from sellbird.integrations.mail_provider import get_mail_provider
from sellbird.integrations.smtp_mail import ImapReadError
from sellbird.integrations.resend_mail import ResendProvider


def png(width=2, height=1) -> bytes:
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    rows = b"".join(b"\x00" + b"\xff\xff\xff" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def config(email="out@acme.example", name="Sam Rivers", signature=None):
    return SimpleNamespace(
        persona=SimpleNamespace(email=email, name=name, company="Acme"),
        channels=SimpleNamespace(email=SimpleNamespace(
            signature=signature or SignatureConfig())),
    )


def env(api_key="re_test", imap=True):
    return SimpleNamespace(
        resend_api_key=api_key,
        smtp_host="", smtp_port=587, smtp_username="", smtp_password="",
        imap_host="imap.example.com" if imap else "",
        imap_port=993,
        imap_username="out@acme.example" if imap else "",
        imap_password="pw" if imap else "",
    )


class FakeResend:
    """Answers like Resend, and records what was asked."""

    def __init__(self, send=(200, {"id": "em_123"}), lookup=(200, {"message_id": "<real@resend>"}),
                 domains=None, rate_limit_once=False):
        self.send = send
        self.lookup = lookup
        self.domains = domains if domains is not None else [
            {"name": "acme.example", "status": "verified"}]
        self.rate_limit_once = rate_limit_once
        self.requests = []
        self.payloads = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST" and request.url.path == "/emails":
            self.payloads.append(json.loads(request.content))
            if self.rate_limit_once:
                self.rate_limit_once = False
                return httpx.Response(429, headers={"Retry-After": "0"},
                                      json={"message": "Too many requests"})
            status, body = self.send
            return httpx.Response(status, json=body)
        if request.method == "GET" and request.url.path.startswith("/emails/"):
            status, body = self.lookup
            return httpx.Response(status, json=body)
        if request.method == "GET" and request.url.path == "/domains":
            return httpx.Response(200, json={"data": self.domains})
        return httpx.Response(404, json={"message": "not found"})


def provider(fake, *, cfg=None, environment=None):
    return ResendProvider(cfg or config(), environment or env(),
                          transport=httpx.MockTransport(fake))


# ── sending ──

def test_send_posts_the_email_and_reads_back_the_message_id():
    fake = FakeResend()
    result = asyncio_run(provider(fake).send_email("jane@buyer.example", "Hello", "Hi Jane."))
    assert result.ok and result.message_id == "<real@resend>" and result.thread_ref == "em_123"
    [body] = fake.payloads
    assert body["from"] == "Sam Rivers <out@acme.example>"
    assert body["to"] == ["jane@buyer.example"]
    assert body["reply_to"] == ["out@acme.example"]
    assert body["subject"] == "Hello" and body["text"] == "Hi Jane."
    assert "Message-ID" not in body.get("headers", {})
    post = [r for r in fake.requests if r.method == "POST"][0]
    assert post.headers["Authorization"] == "Bearer re_test"
    assert post.headers["User-Agent"].startswith("Sellbird/")


def test_reply_headers_travel_as_custom_headers():
    fake = FakeResend()
    asyncio_run(provider(fake).send_email(
        "jane@buyer.example", "Re: Hello", "Sure.", in_reply_to="<there@acme.example>",
        headers=[("List-Unsubscribe", "<mailto:no@acme.example>")]))
    [body] = fake.payloads
    assert body["headers"]["In-Reply-To"] == "<there@acme.example>"
    assert body["headers"]["References"] == "<there@acme.example>"
    assert body["headers"]["List-Unsubscribe"] == "<mailto:no@acme.example>"


def test_a_failed_message_id_lookup_still_counts_as_sent():
    fake = FakeResend(lookup=(500, {"message": "no"}))
    result = asyncio_run(provider(fake).send_email("jane@buyer.example", "Hello", "Hi."))
    assert result.ok and result.thread_ref == "em_123"
    assert result.message_id == ""


def test_no_key_is_a_definite_failure():
    result = asyncio_run(provider(FakeResend(), environment=env(api_key=""))
                         .send_email("jane@buyer.example", "Hello", "Hi."))
    assert not result.ok and not result.uncertain
    assert "RESEND_API_KEY" in result.error


def test_a_rate_limit_is_waited_out_and_retried():
    fake = FakeResend(rate_limit_once=True)
    result = asyncio_run(provider(fake).send_email("jane@buyer.example", "Hello", "Hi."))
    assert result.ok
    assert len([r for r in fake.requests if r.method == "POST"]) == 2


def test_a_refusal_is_definite_and_says_why():
    fake = FakeResend(send=(403, {"name": "validation_error",
                                  "message": "The acme.example domain is not verified."}))
    result = asyncio_run(provider(fake).send_email("jane@buyer.example", "Hello", "Hi."))
    assert not result.ok and not result.uncertain
    assert "not verified" in result.error
    assert not [r for r in fake.requests if r.method == "GET"]


def test_a_server_error_is_uncertain():
    fake = FakeResend(send=(500, {"message": "boom"}))
    result = asyncio_run(provider(fake).send_email("jane@buyer.example", "Hello", "Hi."))
    assert not result.ok and result.uncertain


def test_connect_errors_and_read_timeouts_differ():
    def connect(request):
        raise httpx.ConnectError("no route", request=request)

    def read_timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    first = asyncio_run(ResendProvider(config(), env(),
                                       transport=httpx.MockTransport(connect))
                        .send_email("jane@buyer.example", "Hello", "Hi."))
    second = asyncio_run(ResendProvider(config(), env(),
                                        transport=httpx.MockTransport(read_timeout))
                         .send_email("jane@buyer.example", "Hello", "Hi."))
    assert not first.ok and not first.uncertain
    assert not second.ok and second.uncertain


def test_a_signature_goes_as_html_with_an_inline_image(tmp_path):
    logo = tmp_path / "logo.png"
    logo.write_bytes(png(200, 100))
    signature = SignatureConfig(logo=str(logo))
    fake = FakeResend()
    asyncio_run(provider(fake, cfg=config(signature=signature))
                .send_email("jane@buyer.example", "Hello", "Hi Jane."))
    [body] = fake.payloads
    assert body["text"] == "Hi Jane."
    assert "<!DOCTYPE html>" in body["html"] and "cid:" in body["html"]
    attachment = body["attachments"][0]
    assert attachment["content_type"] == "image/png"
    assert attachment["content_id"].startswith("logo-")
    assert base64.b64decode(attachment["content"]) == png(200, 100)


# ── replies ──

def test_replies_need_imap_and_say_how_to_fix_it():
    with pytest.raises(ImapReadError) as err:
        asyncio_run(provider(FakeResend(), environment=env(imap=False)).get_replies())
    assert "IMAP_HOST" in str(err.value)


def test_replies_come_from_the_imap_mailbox(monkeypatch):
    sent = []

    def fetch(self, limit):
        sent.append(limit)
        return ["one"]

    monkeypatch.setattr(resend_mail.SmtpImapProvider, "_fetch_unseen", fetch)
    assert asyncio_run(provider(FakeResend()).get_replies(limit=7)) == ["one"]
    assert sent == [7]


# ── test_connection ──

def test_connection_reports_a_bad_key():
    def handler(request):
        return httpx.Response(401, json={"message": "Invalid API key"})

    ok, detail = asyncio_run(ResendProvider(config(), env(),
                                            transport=httpx.MockTransport(handler))
                             .test_connection())
    assert not ok and "401" in detail


def test_connection_reports_an_unverified_domain():
    fake = FakeResend(domains=[{"name": "acme.example", "status": "pending"}])
    ok, detail = asyncio_run(provider(fake).test_connection())
    assert not ok and "isn't verified" in detail


def test_connection_reports_missing_imap():
    fake = FakeResend()
    ok, detail = asyncio_run(provider(fake, environment=env(imap=False)).test_connection())
    assert not ok and "IMAP_HOST" in detail


def test_connection_passes_with_a_verified_domain_and_imap(monkeypatch):
    class FakeImap:
        def __init__(self, host, port):
            self.host, self.port = host, port

        def login(self, user, password):
            assert (user, password) == ("out@acme.example", "pw")

        def logout(self):
            pass

    monkeypatch.setattr(resend_mail.imaplib, "IMAP4_SSL", FakeImap)
    ok, detail = asyncio_run(provider(FakeResend()).test_connection())
    assert ok and "replies read as out@acme.example" in detail


# ── wiring ──

def test_resend_is_a_native_provider():
    cfg = SimpleNamespace(channels=SimpleNamespace(
        email=SimpleNamespace(provider="resend")), persona=None)
    provider_ = get_mail_provider(cfg, env())
    assert isinstance(provider_, ResendProvider)
    assert provider_.name == "resend"
    assert provider_.carries_headers is True


def test_env_config_reads_the_key(monkeypatch):
    from sellbird.config import load_env
    monkeypatch.setenv("RESEND_API_KEY", "re_x")
    assert load_env().resend_api_key == "re_x"


def test_cli_routes_resend_test(monkeypatch):
    import sys
    import sellbird.cli as cli
    import sellbird.config as config
    import sellbird.home as home
    from sellbird.integrations import resend_mail

    monkeypatch.setattr(home, "seed_home", lambda *a, **k: None)
    monkeypatch.setattr(config, "load_config", lambda: SimpleNamespace())
    monkeypatch.setattr(config, "load_env", lambda: SimpleNamespace())

    async def fake(self):
        return True, "Resend verified acme.example; replies read as out@acme.example."

    monkeypatch.setattr(resend_mail.ResendProvider, "test_connection", fake)
    monkeypatch.setattr(sys, "argv", ["sellbird", "resend", "test"])
    with pytest.raises(SystemExit) as exit_:
        cli.main()
    assert exit_.value.code == 0


def asyncio_run(coro):
    import asyncio
    return asyncio.run(coro)
