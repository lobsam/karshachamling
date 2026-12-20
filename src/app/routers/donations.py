"""Razorpay donations: create order → donor pays in Checkout.js → verify / webhook."""

import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app import http, schemas
from app.context import Ctx, get_ctx
from app.db import now_iso
from app.mailer import send_email
from app.turnstile import check_turnstile

router = APIRouter(prefix="/donations", tags=["donations"])
log = logging.getLogger(__name__)
RAZORPAY_API = "https://api.razorpay.com/v1"
# Collect every successful payment automatically, whatever the Razorpay dashboard setting says.
# 7200 minutes (5 days) is the maximum, so bank confirmations that arrive late still count.
AUTO_CAPTURE = {
    "capture": "automatic",
    "capture_options": {"automatic_expiry_period": 7200, "refund_speed": "normal"},
}


def _hmac_ok(secret: str, message: bytes, signature: str) -> bool:
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


async def _send_emails(ctx: Ctx, d: dict) -> None:
    """Thank the donor and tell the monastery."""
    s = ctx.settings
    amount = f"₹{d['amount_paise'] / 100:,.2f}"
    purpose = "General donation"
    if d["project_id"] is not None:
        project = await ctx.db.first("SELECT title FROM projects WHERE id = ?", d["project_id"])
        purpose = project["title"] if project else purpose
    tax = (
        "The society will send your 80G receipt separately.\n"
        if d["donor_pan"]
        else "For an 80G tax receipt, reply with your PAN and address.\n"
    )
    await send_email(
        s,
        to=d["donor_email"],
        reply_to=s.notify_email,
        subject="Thank you for your donation to Karsha Chamling Monastery",
        text=f"Dear {d['donor_name']},\n\n"
        f"Thank you. We have received your donation of {amount}.\n\n"
        f"For: {purpose}\nPayment reference: {d['razorpay_payment_id']}\n\n"
        f"This email confirms your payment; it is not a tax receipt. {tax}\n"
        "Karsha Chamling Monastery, Zanskar, Ladakh\n",
    )
    await send_email(
        s,
        to=s.notify_email,
        reply_to=d["donor_email"],
        subject=f"[Website] Donation of {amount} — {d['donor_name']}",
        text=f"{d['donor_name']} <{d['donor_email']}> donated {amount}.\n\n"
        f"For: {purpose}\n80G receipt requested: {'yes' if d['donor_pan'] else 'no'}\n"
        f"Message: {d['message'] or '—'}\n\n(Donation #{d['id']} in /admin/donations)",
    )


async def _mark_paid(ctx: Ctx, order_id: str, payment_id: str) -> dict | None:
    """Safe to call repeatedly: the browser and the webhook both report each payment."""
    newly_paid = await ctx.db.run(
        "UPDATE donations SET status = 'paid', razorpay_payment_id = ?, paid_at = ?, "
        "updated_at = ? WHERE razorpay_order_id = ? AND status != 'paid'",
        payment_id, now_iso(), now_iso(), order_id,
    )  # fmt: skip
    donation = await ctx.db.first("SELECT * FROM donations WHERE razorpay_order_id = ?", order_id)
    if newly_paid and donation:
        await _send_emails(ctx, donation)
    return donation


@router.post("/order", response_model=schemas.DonationOrderOut, status_code=201)
async def create_order(
    data: schemas.DonationOrderIn, request: Request, ctx: Ctx = Depends(get_ctx)
):
    s = ctx.settings
    if not (s.razorpay_key_id and s.razorpay_key_secret):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Online donations are not set up")
    if data.amount_inr < s.min_donation_inr:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Minimum donation is ₹{s.min_donation_inr}"
        )
    if not data.indian_citizen:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Online donations are only open to Indian citizens for now. Please contact us.",
        )
    await check_turnstile(ctx, data.turnstile_token, request)
    notes = {"purpose": "donation", "donor": data.name[:200]}
    if data.project_id is not None:
        project = await ctx.db.first(
            "SELECT slug FROM projects WHERE id = ? AND status = 'published'", data.project_id
        )
        if not project:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Project not found")
        notes["project"] = project["slug"]
    amount_paise = data.amount_inr * 100
    try:
        r = await http.post(
            f"{RAZORPAY_API}/orders",
            basic_auth=(s.razorpay_key_id, s.razorpay_key_secret),
            json_body={
                "amount": amount_paise,
                "currency": "INR",
                "notes": notes,
                "payment": AUTO_CAPTURE,
            },
        )
    except http.HttpError as e:
        log.exception("Razorpay order creation failed")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Payment provider error, please retry"
        ) from e
    if not r.ok:
        log.error("Razorpay returned %s: %s", r.status, r.text[:300])
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Payment provider error, please retry")
    order_id = r.json()["id"]
    await ctx.db.run(
        "INSERT INTO donations (razorpay_order_id, amount_paise, currency, donor_name, "
        "donor_email, donor_phone, donor_pan, donor_address, message, project_id, indian_citizen) "
        "VALUES (?, ?, 'INR', ?, ?, ?, ?, ?, ?, ?, ?)",
        order_id, amount_paise, data.name, data.email, data.phone, data.pan,
        data.address, data.message, data.project_id, data.indian_citizen,
    )  # fmt: skip
    return {
        "order_id": order_id,
        "key_id": s.razorpay_key_id,
        "amount_paise": amount_paise,
        "currency": "INR",
    }


@router.post("/verify")
async def verify_payment(data: schemas.DonationVerifyIn, ctx: Ctx = Depends(get_ctx)):
    """Called by the browser after Checkout.js succeeds, to show a thank-you page."""
    secret = ctx.settings.razorpay_key_secret
    msg = f"{data.razorpay_order_id}|{data.razorpay_payment_id}".encode()
    if not secret or not _hmac_ok(secret, msg, data.razorpay_signature):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Payment could not be verified")
    donation = await _mark_paid(ctx, data.razorpay_order_id, data.razorpay_payment_id)
    if not donation:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Donation not found")
    return {"ok": True, "amount_paise": donation["amount_paise"], "name": donation["donor_name"]}


@router.post("/webhook")
async def webhook(request: Request, ctx: Ctx = Depends(get_ctx)):
    """Razorpay server-to-server events. This is the source of truth for payment status."""
    secret = ctx.settings.razorpay_webhook_secret
    raw = await request.body()
    if not secret or not _hmac_ok(secret, raw, request.headers.get("x-razorpay-signature", "")):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Bad signature")
    event = json.loads(raw)
    payment = event.get("payload", {}).get("payment", {}).get("entity", {})
    order_id, payment_id = payment.get("order_id"), payment.get("id")
    if event.get("event") in ("payment.captured", "order.paid") and order_id:
        await _mark_paid(ctx, order_id, payment_id)
    elif event.get("event") == "payment.failed" and order_id:
        await ctx.db.run(
            "UPDATE donations SET status = 'failed', updated_at = ? "
            "WHERE razorpay_order_id = ? AND status = 'created'",
            now_iso(), order_id,
        )  # fmt: skip
    elif event.get("event") == "refund.processed" and order_id:
        # amount_refunded is the running total; MAX() because events can arrive out of order
        await ctx.db.run(
            "UPDATE donations SET refunded_paise = MAX(refunded_paise, ?), updated_at = ? "
            "WHERE razorpay_order_id = ?",
            int(payment.get("amount_refunded") or 0), now_iso(), order_id,
        )  # fmt: skip
    return {"ok": True}
