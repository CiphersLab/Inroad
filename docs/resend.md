# Resend

Resend sends email for a domain you have verified with them, over one HTTPS
call per message. Sellbird uses it as a native sending provider: your own
mailbox is still what receives the replies, and Sellbird reads that mailbox
over IMAP.

## Why use it

- No SMTP server to keep alive, and Resend handles the sending reputation of
  your verified domain.
- Works well on a dedicated secondary domain that has SPF and DKIM set up.
- You keep the mailbox: replies arrive where they always did.

The trade-off is one more service and its DNS records, and one honest
limitation: Resend reports bounces and complaints through webhooks, and
Sellbird runs no public webhook endpoint. Bounce mail that lands in the IMAP
inbox is what Sellbird reads. If you need Resend's webhook events, forward them
somewhere Sellbird can read, or keep using Gmail/Microsoft/SMTP.

## Set it up

1. **Verify the domain** at [resend.com/domains](https://resend.com/domains).
   Add the SPF and DKIM records Resend shows you, and wait for "verified".
   The From address must be on this domain.
2. **Create an API key** at [resend.com/api-keys](https://resend.com/api-keys)
   with Sending access.
3. **Point Sellbird at Resend** in `sellbird.yaml` (or `sellbird.local.yaml`,
   which wins after training):

   ```yaml
   channels:
     email:
       enabled: true
       provider: resend
   ```

   The From address is `persona.email`; the display name is `persona.name`.
4. **Fill in the credentials** in `.env`:

   ```ini
   RESEND_API_KEY=re_...

   # Replies: the mailbox that receives mail for that address.
   IMAP_HOST=imap.gmail.com
   IMAP_PORT=993
   IMAP_USERNAME=you@yourdomain.com
   IMAP_PASSWORD=your-app-password
   ```

   IMAP is the same reader the SMTP provider uses; `IMAP_*` does not default to
   anything here, so all four values are needed. A Google Workspace mailbox
   needs an app password.
5. **Check it**: `sellbird warmup` names the sending domain and checks its DNS.
   `sellbird resend test` checks the API key, the domain's verification and the
   IMAP login in one go. In the dashboard, Set up → Sending and keys has a
   Resend row for the key, and the Set up checklist shows whether the key and
   IMAP login are in place.

## What Sellbird sends

One plain-text email per send, with:

- `From` = your persona name and address, `To` = one recipient, and a
  `Reply-To` that is the same mailbox (so replies come back to you);
- `Message-ID` set by Resend, read back with `GET /emails/{id}` so replies and
  follow-ups thread correctly;
- `In-Reply-To` and `References` on replies and follow-ups;
- every custom header a send hook asks for, such as `List-Unsubscribe`;
- with `channels.email.signature.logo` set, the same HTML-plus-inline-logo
  version the other native providers send.

A rate limit (429) is waited out and retried; a 4xx is a definite refusal and
the email is marked failed with Resend's own reason; a 5xx or a dropped
connection is marked "may have been sent" and never retried.

## What to expect

- **The daily cap, warmup, send window, Precleared and the approval queue** all
  work as they do for Gmail, Microsoft 365 and SMTP: Resend is a native
  provider.
- **Replies are read over IMAP**, not from Resend. Without the IMAP settings the
  Handler holds sending and Today says why, rather than reporting silence.
- **Bounces** are only what arrives in that mailbox. Resend's bounce webhook is
  not consumed by Sellbird.
- **Extra sending inboxes** work as they do with the other native providers:
  each one is connected with its own Google/Microsoft/SMTP login, and its
  messages still leave through that inbox's own provider. The main mailbox is
  the Resend one.
