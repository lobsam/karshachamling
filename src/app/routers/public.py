"""Read-only endpoints for the public website (published content only), plus the contact form."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response

from app import schemas
from app.context import Ctx, get_ctx
from app.db import now_iso
from app.mailer import send_email
from app.media_repo import attach_covers
from app.turnstile import check_turnstile

router = APIRouter(tags=["public"])


async def _list(ctx: Ctx, table: str, where: str, params: list, order: str, page: int, limit: int):
    w = f"status = 'published' AND {where}"
    total = await ctx.db.first(f"SELECT COUNT(*) AS n FROM {table} WHERE {w}", *params)
    rows = await ctx.db.all(
        f"SELECT * FROM {table} WHERE {w} ORDER BY {order} LIMIT ? OFFSET ?",
        *params, limit, (page - 1) * limit,
    )  # fmt: skip
    items = await attach_covers(ctx.db, rows, ctx.settings.media_public_base_url)
    return {"items": items, "total": total["n"]}


async def _one(ctx: Ctx, table: str, slug: str) -> dict:
    row = await ctx.db.first(f"SELECT * FROM {table} WHERE slug = ? AND status = 'published'", slug)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return (await attach_covers(ctx.db, [row], ctx.settings.media_public_base_url))[0]


def _filters(**values) -> tuple[list[str], list]:
    """SQL conditions for the optional filters that were given."""
    where, params = [], []
    for column, value in values.items():
        if value is not None:
            where.append(f"{column} = ?")
            params.append(value)
    return where, params


@router.get("/news", response_model=schemas.Paginated[schemas.NewsOut])
async def list_news(
    category: schemas.NewsCategory | None = None,
    featured: bool | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(12, ge=1, le=100),
    ctx: Ctx = Depends(get_ctx),
):
    where, params = _filters(category=category, is_featured=featured)
    w = " AND ".join(where) or "1 = 1"
    return await _list(ctx, "news", w, params, "published_at DESC, id DESC", page, limit)


@router.get("/news/{slug}", response_model=schemas.NewsOut)
async def get_news(slug: str, ctx: Ctx = Depends(get_ctx)):
    return await _one(ctx, "news", slug)


LUNAR_ORDER = "lunar_month IS NULL, lunar_month, lunar_day IS NULL, lunar_day"


@router.get("/events", response_model=schemas.Paginated[schemas.EventOut])
async def list_events(
    when: Literal["upcoming", "past", "all"] = "upcoming",
    order: Literal["date", "lunar"] = Query(
        "date", description="`lunar` sorts by Tibetan lunar month and day (annual calendar)"
    ),
    category: schemas.EventCategory | None = None,
    featured: bool | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    ctx: Ctx = Depends(get_ctx),
):
    where, params = _filters(category=category, is_featured=featured)
    # An event is "upcoming" until it has finished (end_at, or start_at if no end).
    # Events without a Gregorian date yet (only a lunar date) count as upcoming.
    ends = "COALESCE(end_at, start_at)"
    if when == "upcoming":
        where.append(f"({ends} >= ? OR start_at IS NULL)")
        params.append(now_iso())
        by_date = "start_at IS NULL, start_at ASC, " + LUNAR_ORDER
    elif when == "past":
        where.append(f"{ends} < ?")
        params.append(now_iso())
        by_date = "start_at DESC"
    else:
        by_date = "start_at IS NULL, start_at DESC, " + LUNAR_ORDER
    sort = f"{LUNAR_ORDER}, start_at ASC" if order == "lunar" else by_date
    w = " AND ".join(where) or "1 = 1"
    return await _list(ctx, "events", w, params, f"{sort}, id", page, limit)


@router.get("/events/{slug}", response_model=schemas.EventOut)
async def get_event(slug: str, ctx: Ctx = Depends(get_ctx)):
    return await _one(ctx, "events", slug)


@router.get("/projects", response_model=list[schemas.ProjectOut])
async def list_projects(featured: bool | None = None, ctx: Ctx = Depends(get_ctx)):
    where, params = _filters(is_featured=featured)
    w = " AND ".join(where) or "1 = 1"
    return (await _list(ctx, "projects", w, params, "position, id", 1, 200))["items"]


@router.get("/projects/{slug}", response_model=schemas.ProjectOut)
async def get_project(slug: str, ctx: Ctx = Depends(get_ctx)):
    return await _one(ctx, "projects", slug)


@router.get("/guide", response_model=list[schemas.GuideOut])
async def get_guide(ctx: Ctx = Depends(get_ctx)):
    return (await _list(ctx, "guide_sections", "1 = 1", [], "position, id", 1, 200))["items"]


@router.get("/pages", response_model=list[schemas.PageOut])
async def list_pages(ctx: Ctx = Depends(get_ctx)):
    return (await _list(ctx, "pages", "1 = 1", [], "title", 1, 200))["items"]


@router.get("/pages/{slug}", response_model=schemas.PageOut)
async def get_page(slug: str, ctx: Ctx = Depends(get_ctx)):
    return await _one(ctx, "pages", slug)


@router.get("/media/{key:path}", include_in_schema=False)
async def serve_media(key: str, ctx: Ctx = Depends(get_ctx)):
    """Serve files from R2. In production images come from media.karshachamling.org instead."""
    found = await ctx.storage.get(key)
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    data, content_type = found
    return Response(
        data, media_type=content_type, headers={"Cache-Control": "public, max-age=3600"}
    )


# ---------- Contact form ----------


async def _notify_new_message(ctx: Ctx, msg: dict) -> None:
    await send_email(
        ctx.settings,
        to=ctx.settings.notify_email,
        reply_to=msg["email"],
        subject=f"[Website] {msg['subject'] or 'New message'} — {msg['name']}",
        text=f"From: {msg['name']} <{msg['email']}>\n\n{msg['message']}\n\n"
        f"(Message #{msg['id']} in /admin/messages)",
    )


@router.post("/contact", status_code=status.HTTP_201_CREATED)
async def contact(data: schemas.ContactIn, request: Request, ctx: Ctx = Depends(get_ctx)):
    await check_turnstile(ctx, data.turnstile_token, request)
    msg = await ctx.db.first(
        "INSERT INTO contact_messages (name, email, subject, message) VALUES (?, ?, ?, ?) "
        "RETURNING *",
        data.name, data.email, data.subject, data.message,
    )  # fmt: skip
    await _notify_new_message(ctx, msg)
    return {"ok": True}
