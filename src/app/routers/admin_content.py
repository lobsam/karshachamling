"""Create / edit / delete for News, Events, Projects, Visitor Guide and Pages (login required)."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app import schemas
from app.context import Ctx, get_ctx
from app.db import now_iso, to_db_dt
from app.media_repo import attach_covers
from app.security import get_current_user
from app.utils import clean_html, slugify, trigger_site_rebuild

COMMON_FIELDS = [
    "slug", "title", "title_bo", "summary", "summary_bo", "body", "body_bo", "status",
    "cover_image_id",
]  # fmt: skip
DATETIME_FIELDS = {"published_at", "start_at", "end_at"}

Prepare = Callable[[Ctx, dict, dict | None], Awaitable[None]]


@dataclass
class Collection:
    path: str
    table: str
    in_schema: type[schemas.ContentIn]
    out_schema: type[schemas.ContentOut]
    admin_out_schema: type[schemas.ContentOut]
    order_by: str
    extra_fields: list[str] = field(default_factory=list)
    prepare: Prepare | None = None

    @property
    def fields(self) -> list[str]:
        return COMMON_FIELDS + self.extra_fields + ["updated_by_id"]

    def has(self, name: str) -> bool:
        return name in self.extra_fields


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


async def _prepare_news(ctx: Ctx, values: dict, existing: dict | None) -> None:
    if values["status"] == "published" and not values.get("published_at"):
        values["published_at"] = (existing or {}).get("published_at") or now_iso()


async def _prepare_event(ctx: Ctx, values: dict, existing: dict | None) -> None:
    if not values.get("start_at") and not values.get("lunar_month"):
        raise _unprocessable("Give a date or a Tibetan lunar month")
    if values.get("end_at") and not values.get("start_at"):
        raise _unprocessable("An end date needs a start date")
    if values.get("end_at") and values["end_at"] < values["start_at"]:
        raise _unprocessable("End must be after start")
    if values.get("lunar_day") and not values.get("lunar_month"):
        raise _unprocessable("A lunar day needs a lunar month")
    if values.get("lunar_day_end"):
        if not values.get("lunar_day"):
            raise _unprocessable("A last lunar day needs a first lunar day")
        if values["lunar_day_end"] < values["lunar_day"]:
            raise _unprocessable("Last lunar day must be after the first")
    if not values.get("start_at"):
        values["date_tbc"] = True  # no Gregorian date yet


def _prepare_position(table: str) -> Prepare:
    async def prepare(ctx: Ctx, values: dict, existing: dict | None) -> None:
        if values.get("position") is None:
            if existing:
                values["position"] = existing["position"]
            else:
                row = await ctx.db.first(f"SELECT COALESCE(MAX(position), 0) AS p FROM {table}")
                values["position"] = row["p"] + 1

    return prepare


COLLECTIONS = [
    Collection(
        "news", "news", schemas.NewsIn, schemas.NewsOut, schemas.NewsAdminOut,
        "published_at IS NOT NULL, published_at DESC, id DESC",
        ["published_at", "category", "is_featured"], _prepare_news,
    ),
    Collection(
        "events", "events", schemas.EventIn, schemas.EventOut, schemas.EventAdminOut,
        "start_at IS NULL, start_at DESC, lunar_month, lunar_day, id DESC",
        ["start_at", "end_at", "date_tbc", "lunar_month", "lunar_day", "lunar_day_end",
         "category", "is_featured", "location", "location_bo"],
        _prepare_event,
    ),
    Collection(
        "projects", "projects", schemas.ProjectIn, schemas.ProjectOut, schemas.ProjectAdminOut,
        "position ASC, id ASC", ["position", "is_featured"], _prepare_position("projects"),
    ),
    Collection(
        "guide", "guide_sections", schemas.GuideIn, schemas.GuideOut, schemas.GuideAdminOut,
        "position ASC, id ASC", ["position"], _prepare_position("guide_sections"),
    ),
    Collection(
        "pages", "pages", schemas.PageIn, schemas.PageOut, schemas.PageAdminOut, "title ASC"
    ),
]  # fmt: skip


async def unique_slug(ctx: Ctx, table: str, wanted: str, exclude_id: int | None = None) -> str:
    base = slugify(wanted)
    slug, n = base, 2
    while await ctx.db.first(
        f"SELECT 1 FROM {table} WHERE slug = ? AND id != ?", slug, exclude_id or 0
    ):
        slug, n = f"{base}-{n}", n + 1
    return slug


async def load(ctx: Ctx, c: Collection, item_id: int) -> dict:
    row = await ctx.db.first(f"SELECT * FROM {c.table} WHERE id = ?", item_id)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return row


async def to_out(ctx: Ctx, rows: list[dict]) -> list[dict]:
    """Admin output: cover image plus who last edited each item."""
    rows = await attach_covers(ctx.db, rows, ctx.settings.media_public_base_url)
    ids = sorted({r["updated_by_id"] for r in rows if r.get("updated_by_id")})
    users: dict[int, dict] = {}
    if ids:
        marks = ",".join("?" * len(ids))
        for u in await ctx.db.all(f"SELECT id, name FROM users WHERE id IN ({marks})", *ids):
            users[u["id"]] = u
    for r in rows:
        r["updated_by"] = users.get(r.get("updated_by_id"))
    return rows


async def _values(
    ctx: Ctx, c: Collection, data: schemas.ContentIn, existing: dict | None, user: dict
) -> dict:
    values = data.model_dump()
    if values.get("cover_image_id") is not None and not await ctx.db.first(
        "SELECT 1 FROM media WHERE id = ?", values["cover_image_id"]
    ):
        raise _unprocessable("Cover image not found")
    values["body"] = clean_html(values["body"])
    values["body_bo"] = clean_html(values["body_bo"])
    for k in DATETIME_FIELDS & values.keys():
        values[k] = to_db_dt(values[k])
    values["slug"] = await unique_slug(
        ctx, c.table, data.slug or data.title, existing["id"] if existing else None
    )
    values["updated_by_id"] = user["id"]
    if c.prepare:
        await c.prepare(ctx, values, existing)
    return {k: values.get(k) for k in c.fields}


async def _unfeature_others(ctx: Ctx, c: Collection, row: dict) -> None:
    """Only one item per collection is featured: featuring a new one replaces the old one."""
    if c.has("is_featured") and row["is_featured"]:
        await ctx.db.run(
            f"UPDATE {c.table} SET is_featured = 0 WHERE is_featured = 1 AND id != ?", row["id"]
        )


def build_router(c: Collection) -> APIRouter:
    router = APIRouter(prefix=f"/admin/{c.path}", tags=[f"admin:{c.path}"])
    In, Out = c.in_schema, c.admin_out_schema

    @router.get("", response_model=schemas.Paginated[Out])
    async def list_items(
        q: str = "",
        status_: schemas.Status | None = Query(None, alias="status"),
        category: str | None = Query(None, description="News and events only"),
        featured: bool | None = Query(None, description="News, events and projects only"),
        page: int = Query(1, ge=1),
        limit: int = Query(50, ge=1, le=200),
        ctx: Ctx = Depends(get_ctx),
        _=Depends(get_current_user),
    ):
        where, params = ["1 = 1"], []
        if q:
            where.append("(title LIKE ? OR title_bo LIKE ?)")
            params += [f"%{q}%", f"%{q}%"]
        if status_:
            where.append("status = ?")
            params.append(status_)
        for name, value in (("category", category), ("is_featured", featured)):
            if value is None:
                continue
            if not c.has(name):
                raise _unprocessable(f"{c.path} cannot be filtered by {name.removeprefix('is_')}")
            where.append(f"{name} = ?")
            params.append(value)
        w = " AND ".join(where)
        total = await ctx.db.first(f"SELECT COUNT(*) AS n FROM {c.table} WHERE {w}", *params)
        rows = await ctx.db.all(
            f"SELECT * FROM {c.table} WHERE {w} ORDER BY {c.order_by} LIMIT ? OFFSET ?",
            *params, limit, (page - 1) * limit,
        )  # fmt: skip
        return {"items": await to_out(ctx, rows), "total": total["n"]}

    @router.get("/{item_id}", response_model=Out)
    async def get_item(item_id: int, ctx: Ctx = Depends(get_ctx), _=Depends(get_current_user)):
        return (await to_out(ctx, [await load(ctx, c, item_id)]))[0]

    @router.post("", response_model=Out, status_code=status.HTTP_201_CREATED)
    async def create_item(
        data: In,  # type: ignore[valid-type]
        ctx: Ctx = Depends(get_ctx),
        user: dict = Depends(get_current_user),
    ):
        values = await _values(ctx, c, data, None, user)
        cols = ", ".join(values)
        marks = ", ".join("?" * len(values))
        row = await ctx.db.first(
            f"INSERT INTO {c.table} ({cols}) VALUES ({marks}) RETURNING *", *values.values()
        )
        await _unfeature_others(ctx, c, row)
        if row["status"] == "published":
            await trigger_site_rebuild(ctx.settings)
        return (await to_out(ctx, [row]))[0]

    @router.put("/{item_id}", response_model=Out)
    async def update_item(
        item_id: int,
        data: In,  # type: ignore[valid-type]
        ctx: Ctx = Depends(get_ctx),
        user: dict = Depends(get_current_user),
    ):
        existing = await load(ctx, c, item_id)
        values = await _values(ctx, c, data, existing, user)
        sets = ", ".join(f"{k} = ?" for k in values)
        row = await ctx.db.first(
            f"UPDATE {c.table} SET {sets}, updated_at = ? WHERE id = ? RETURNING *",
            *values.values(), now_iso(), item_id,
        )  # fmt: skip
        await _unfeature_others(ctx, c, row)
        if existing["status"] == "published" or row["status"] == "published":
            await trigger_site_rebuild(ctx.settings)
        return (await to_out(ctx, [row]))[0]

    @router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_item(item_id: int, ctx: Ctx = Depends(get_ctx), _=Depends(get_current_user)):
        existing = await load(ctx, c, item_id)
        await ctx.db.run(f"DELETE FROM {c.table} WHERE id = ?", item_id)
        if existing["status"] == "published":
            await trigger_site_rebuild(ctx.settings)

    if c.has("position"):

        @router.post("/reorder", status_code=status.HTTP_204_NO_CONTENT)
        async def reorder(
            data: schemas.ReorderIn, ctx: Ctx = Depends(get_ctx), _=Depends(get_current_user)
        ):
            ids = {r["id"] for r in await ctx.db.all(f"SELECT id FROM {c.table}")}
            if len(data.ids) != len(ids) or set(data.ids) != ids:
                raise _unprocessable("Send every id exactly once")
            await ctx.db.batch(
                [
                    (f"UPDATE {c.table} SET position = ? WHERE id = ?", (pos, item_id))
                    for pos, item_id in enumerate(data.ids, start=1)
                ]
            )
            await trigger_site_rebuild(ctx.settings)

    return router


routers = [build_router(c) for c in COLLECTIONS]
