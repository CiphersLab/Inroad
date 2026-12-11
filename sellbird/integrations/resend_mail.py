"""Resend provider — sending through Resend, replies from the same mailbox.

Resend is a sending API for a domain you have verified with them: one HTTPS
call per email, no SMTP. It has no mailbox to read, so replies are read over
IMAP from the address the mail actually lands in (usually the same domain's
Google Workspace or Microsoft 365 mailbox). That keeps Sellbird's promise to
handle replies: with ``IMAP_*`` unset the Handler refuses to run rather than
pretending no one answered.

.env:
    RESEND_API_KEY=re_...          # https://resend.com/api-keys
    IMAP_HOST=                     # for replies
    IMAP_PORT=993
    IMAP_USERNAME=
    IMAP_PASSWORD=

The From address is the persona email (or an inbox's own address). Its domain
must be verified at https://resend.com/domains, with Resend's SPF and DKIM
records in place. Resend sets the real ``Message-ID`` at send time, so it is
read back with GET /emails/{id}: that is what Sellbird matches replies and
follow-ups against.

Bounces and complaints are reported by Resend over webhooks; Sellbird does not
run a public webhook endpoint, so bounce mail that arrives in the IMAP inbox is
what it sees. Enable Resend's webhooks only if you forward them somewhere
Sellbird can read.
"""

import asyncio
import base64
import imaplib
import logging
from email.utils import formataddr

import httpx

from sellbird.integrations.mail_provider import InboundMessage, SendResult
from sellbird.integrations.signature import (
    SignatureError,
    load_signature,
    render_html,
)
from sellbird.integrations.smtp_mail import (
    ImapReadError,
    SmtpImapProvider,
    imap_problem,
)

logger = logging.getLogger("sellbird.resend")

API_BASE = "https://api.resend.com"
REQUEST_TIMEOUT = httpx.Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0)
# Resend's default limit is 2 requests/second. A 429 is a definite refusal, so
# it is safe to wait and try again; anything else is left to the sender.
MAX_RATE_LIMIT_RETRIES = 3
RATE_LIMIT_WAIT_SECONDS = 5.0
# Asking for the Message-ID is a second call; it must not hold up the send.
LOOKUP_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)
USER_AGENT = "Sellbird/0.5 (+https://sellbird.ai)"


class ResendError(Exception):
    """A refusal from Resend. ``uncertain`` means the email may still have been
    accepted (a 5xx after the request went out), so it must never be retried."""

    def __init__(self, message: str, *, uncertain: bool = False):
        super().__init__(message)
        self.uncertain = uncertain


def _message(resp: httpx.Response) -> str:
    """Resend's own explanation, or the status line."""
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            text = payload.get("message") or payload.get("error") or ""
            name = payload.get("name") or ""
            if text:
                return f"{name}: {text}".strip(": ") if name else str(text)
    except ValueError:
        pass
    return f"HTTP {resp.status_code}"


class ResendProvider(SmtpImapProvider):
    """Send with Resend; read replies from the mailbox over IMAP."""

    name = "resend"
    carries_headers = True

    def __init__(self, config, env, *, identity=None, api_key: str | None = None,
                 transport: httpx.AsyncBaseTransport | None = None):
        super().__init__(config, env, identity=identity)
        self.api_key = (getattr(env, "resend_api_key", "") if api_key is None
                        else api_key).strip()
        # Tests hand in an httpx.MockTransport; production opens its own.
        self.transport = transport

    def is_configured(self) -> bool:
        """Sending needs the key and a From address; replies need IMAP too and
        say so separately, so a missing mailbox is never mistaken for quiet."""
        return bool(self.api_key and self.identity.address)

    def imap_configured(self) -> bool:
        return bool(self.imap_host and self.imap_user and self.imap_pass)

    async def get_replies(self, limit: int = 50) -> list[InboundMessage]:
        if not self.imap_configured():
            raise ImapReadError(
                "Resend can't read replies by itself. Set IMAP_HOST, IMAP_USERNAME and "
                "IMAP_PASSWORD in .env to the mailbox that receives replies "
                "(for example your Google Workspace mailbox on that domain), then "
                "restart Sellbird.")
        return await super().get_replies(limit)

    def _client(self, timeout=REQUEST_TIMEOUT) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=timeout,
            transport=self.transport,
            headers={"Authorization": f"Bearer {self.api_key}",
                     "User-Agent": USER_AGENT},
        )

    async def send_email(
        self,
        to_email: str,
        subject: str,
        body: str,
        thread_ref: str = "",
        in_reply_to: str = "",
        headers=(),
    ) -> SendResult:
        try:
            sig = load_signature(self.config)
        except SignatureError as e:
            return SendResult(ok=False, error=f"signature: {e}"[:300])
        address = (self.identity.address or "").strip()
        if not self.api_key:
            return SendResult(ok=False, error="RESEND_API_KEY is missing from .env")
        if not address:
            return SendResult(ok=False, error="No From address (persona.email) is set")

        custom = {}
        if in_reply_to:
            custom["In-Reply-To"] = in_reply_to
            custom["References"] = in_reply_to
        for name, value in headers:
            custom[str(name)] = str(value)
        payload = {
            "from": formataddr((self.identity.display_name, address)),
            "to": [to_email],
            "reply_to": [address],
            "subject": subject,
            "text": body,
        }
        if custom:
            payload["headers"] = custom
        if sig is not None:
            payload["html"] = render_html(body, sig)
            payload["attachments"] = [{
                "filename": sig.filename,
                "content": base64.b64encode(sig.data).decode("ascii"),
                "content_type": sig.mime,
                "content_id": sig.content_id,
            }]

        try:
            email_id = await self._post(payload)
        except ResendError as e:
            logger.error(f"Resend send to {to_email} failed: {e}")
            return SendResult(ok=False, error=str(e)[:300], uncertain=e.uncertain)
        except Exception as e:
            uncertain = not isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout))
            logger.error(f"Resend send to {to_email} failed: {e}")
            return SendResult(ok=False, error=str(e)[:300], uncertain=uncertain)

        real_id = await self._lookup_message_id(email_id)
        return SendResult(ok=True, message_id=real_id, thread_ref=email_id)

    async def _post(self, payload: dict) -> str:
        """POST /emails, waiting out Resend's rate limit. Returns the email id."""
        async with self._client() as client:
            for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
                resp = await client.post(f"{API_BASE}/emails", json=payload)
                if resp.status_code == 200 or resp.status_code == 201:
                    try:
                        email_id = str(resp.json().get("id") or "")
                    except ValueError:
                        email_id = ""
                    if not email_id:
                        raise ResendError("Resend accepted the email but returned no id.")
                    return email_id
                if resp.status_code == 429 and attempt < MAX_RATE_LIMIT_RETRIES:
                    wait = self._retry_after(resp)
                    logger.info(f"Resend rate limit hit; retrying in {wait:.1f}s.")
                    await asyncio.sleep(wait)
                    continue
                # A 5xx may have come after the request was accepted.
                raise ResendError(_message(resp), uncertain=resp.status_code >= 500)
        raise ResendError("Resend rate limit: too many sends at once.")

    @staticmethod
    def _retry_after(resp: httpx.Response) -> float:
        raw = (resp.headers.get("retry-after") or "").strip()
        try:
            return min(max(float(raw), 0.0), RATE_LIMIT_WAIT_SECONDS)
        except ValueError:
            return 1.0

    async def _lookup_message_id(self, email_id: str) -> str:
        """The RFC Message-ID Resend assigned, or "" if it can't be read.
        Lookup failures never turn a sent email into a failed one."""
        try:
            async with self._client(LOOKUP_TIMEOUT) as client:
                resp = await client.get(f"{API_BASE}/emails/{email_id}")
            if resp.status_code != 200:
                return ""
            data = resp.json()
            return str(data.get("message_id") or "").strip()
        except (httpx.HTTPError, ValueError) as e:
            logger.warning(f"Resend sent {email_id} but its Message-ID couldn't be read: {e}")
            return ""

    async def test_connection(self) -> tuple[bool, str]:
        if not self.is_configured():
            return False, ("RESEND_API_KEY and a From address (persona.email) are needed "
                           "for Resend.")
        domain = (self.identity.address.split("@")[-1] or "").lower()
        try:
            async with self._client() as client:
                resp = await client.get(f"{API_BASE}/domains")
        except httpx.HTTPError as e:
            return False, f"Couldn't reach Resend: {type(e).__name__}"
        if resp.status_code == 401:
            return False, "Resend refused the API key (401)."
        if resp.status_code != 200:
            return False, f"Resend returned {_message(resp)}"
        try:
            data = resp.json().get("data") or []
        except (ValueError, AttributeError):
            data = []
        verified = {str(d.get("name", "")).lower() for d in data
                    if isinstance(d, dict) and d.get("status") == "verified"}
        if domain not in verified and domain != "resend.dev":
            return False, (f"{domain} isn't verified in Resend. Add it at "
                           "https://resend.com/domains with Resend's SPF and DKIM records, "
                           "then try again.")
        if not self.imap_configured():
            return False, ("Resend can send as this address, but replies can't be read "
                           "yet: set IMAP_HOST, IMAP_USERNAME and IMAP_PASSWORD in .env "
                           "to the mailbox that receives replies.")
        loop = asyncio.get_running_loop()

        def _imap_check():
            conn = imaplib.IMAP4_SSL(self.imap_host, self.imap_port)
            try:
                conn.login(self.imap_user, self.imap_pass)
            finally:
                try:
                    conn.logout()
                except Exception:
                    pass

        try:
            await loop.run_in_executor(None, _imap_check)
        except Exception as e:
            return False, f"Resend OK, but IMAP failed: {imap_problem(self.imap_user, e)}"
        return True, (f"Resend verified {domain}; replies read as {self.imap_user}.")
