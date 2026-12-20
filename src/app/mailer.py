"""Plain-text email through Resend (https://resend.com)."""

import logging

from app import http
from app.config import Settings

log = logging.getLogger(__name__)


async def send_email(
    settings: Settings, *, to: str, subject: str, text: str, reply_to: str = ""
) -> None:
    """Send one email. Does nothing when email is not configured, and never raises:
    a mail problem must not fail the request that triggered it."""
    if not (settings.resend_api_key and settings.email_from and to):
        return
    body = {"from": settings.email_from, "to": [to], "subject": subject, "text": text}
    if reply_to:
        body["reply_to"] = reply_to
    try:
        r = await http.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {settings.resend_api_key}"},
            json_body=body,
        )
        if not r.ok:
            log.error("Resend returned %s: %s", r.status, r.text[:300])
    except http.HttpError:
        log.exception("Could not send email")
