"""Cloudflare Turnstile spam check for the public forms."""

import logging

from fastapi import HTTPException, Request, status

from app import http
from app.context import Ctx

log = logging.getLogger(__name__)


async def _is_human(ctx: Ctx, token: str, ip: str | None) -> bool:
    secret = ctx.settings.turnstile_secret
    if not secret:
        return True
    try:
        r = await http.post(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            form={"secret": secret, "response": token, "remoteip": ip or ""},
        )
        return bool(r.json().get("success"))
    except (http.HttpError, ValueError):
        log.exception("Turnstile verification failed")
        return False


async def check_turnstile(ctx: Ctx, token: str, request: Request) -> None:
    """Reject the request unless Turnstile accepts the token (no-op without TURNSTILE_SECRET)."""
    if not await _is_human(ctx, token, request.headers.get("cf-connecting-ip")):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Spam check failed, please try again")
