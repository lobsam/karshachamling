# Karsha Chamling — backend

FastAPI API for **karshachamling.org**. It runs as a **Cloudflare Python Worker**, with
**D1** as the database and **R2** for images.

It provides:
- the public site's content
- the `/admin` API: News, Events, Projects, Visitor Guide, Pages, Media, Messages, Donations, Users
- **Razorpay** donations

```
src/worker.py          Worker entry point
src/app/               FastAPI app (routers/, db.py = D1 layer, storage.py = R2 layer)
migrations/            D1 schema (plain SQLite SQL)
tests/                 run on normal Python with sqlite3 standing in for D1
wrangler.jsonc         Worker config: D1 + R2 bindings, vars
```

## Run locally

You need [`uv`](https://docs.astral.sh/uv/) and Node.js (`brew install uv node`).

```bash
uv sync
cp .dev.vars.example .dev.vars                                         # local secrets
uv run pywrangler d1 migrations apply karshachamling --local           # create tables
uv run pywrangler dev                                                  # http://localhost:8787
```

Local D1 and R2 are simulated by wrangler and saved in `.wrangler/state`.
- API docs: http://localhost:8787/docs
- Run the tests with `uv run pytest`.

### Create the first admin user

Hash a password, then insert the user:

```bash
HASH=$(uv run python -c "import sys; sys.path.insert(0,'src'); from app.security import hash_password; print(hash_password(input('Password: ')))")
npx wrangler d1 execute karshachamling --local --command \
  "INSERT INTO users (email, name, role, password_hash) VALUES ('you@example.org', 'Your Name', 'admin', '$HASH')"
```

For the real database, use `--remote` instead of `--local`. Once you're signed in, create
more users from `/admin/users`.

### Test donations (no real money)

1. In the Razorpay dashboard, switch to **Test mode** and create API keys (Account & Settings →
   API keys).
2. Put `RAZORPAY_KEY_ID` (starts with `rzp_test_`) and `RAZORPAY_KEY_SECRET` in `.dev.vars`,
   then restart `pywrangler dev`.
3. Open http://localhost:5173/donate and pay with one of Razorpay's
   [test cards](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/#2-test-integration)
   or the UPI ID `success@razorpay`. The donation appears in `/admin/donations`.

Razorpay can't reach `localhost`, so webhooks (and therefore refunds) don't arrive locally. The
browser confirms the payment instead.

## Deploy to Cloudflare

You need the **Workers Paid** plan ($5/month). The free plan allows only 10 ms of CPU per
request, which is too little for password hashing and image resizing.

1. Run `npx wrangler login`.
2. Run `npx wrangler d1 create karshachamling`. Put the printed `database_id` into both D1
   blocks of `wrangler.jsonc`.
3. Run `npx wrangler r2 bucket create karshachamling-media`. Then, in the dashboard, open
   R2 → bucket → Settings → Custom Domains and add `media.karshachamling.org`.
4. Run `uv run pywrangler d1 migrations apply karshachamling --remote`.
5. Set the secrets (each command prompts for the value):
   ```bash
   npx wrangler secret put JWT_SECRET --env production      # 32+ random characters
   npx wrangler secret put RAZORPAY_KEY_ID --env production
   npx wrangler secret put RAZORPAY_KEY_SECRET --env production
   npx wrangler secret put RAZORPAY_WEBHOOK_SECRET --env production
   ```
   Optional secrets: `TURNSTILE_SECRET`, `CF_PAGES_DEPLOY_HOOK`, `RESEND_API_KEY`,
   `EMAIL_FROM`, `NOTIFY_EMAIL`.
6. Uncomment the `routes` entry for `api.karshachamling.org` in `wrangler.jsonc`, then run
   `uv run pywrangler deploy --env production`.
7. **Razorpay (Live mode):** add a webhook to `<API URL>/donations/webhook` for the events
   `payment.captured`, `order.paid`, `payment.failed` and `refund.processed`, with the same
   secret as `RAZORPAY_WEBHOOK_SECRET`. The API URL is `https://api.karshachamling.org` once
   step 6 is done, until then the Worker's `workers.dev` address. Then make one small real
   donation and check that it shows in `/admin/donations`.
8. **Recommended:** put Cloudflare Access (Zero Trust) in front of `karshachamling.org/admin*`.

Schema changes go in a new numbered file in `migrations/`. Apply it with the same
`migrations apply` command (`--local`, then `--remote`).

## API overview

| Area | Endpoints | Who |
|---|---|---|
| Public content | `GET /news?category=&featured=`, `/news/{slug}`, `/events?when=upcoming\|past\|all&order=date\|lunar&category=&featured=`, `/events/{slug}`, `/projects?featured=`, `/projects/{slug}`, `/guide`, `/pages`, `/pages/{slug}` | anyone (published only) |
| Contact | `POST /contact` | anyone (Turnstile-protected) |
| Donations | `POST /donations/order` (optional `project_id`), `/donations/verify`, `/donations/webhook` | anyone (orders Turnstile-protected) / Razorpay |
| Auth | `POST /auth/login`, `/auth/logout`, `/auth/password`, `GET /auth/me` | — |
| Content admin | `GET/POST /admin/{news,events,projects,guide,pages}`, `GET/PUT/DELETE /admin/{type}/{id}`, `POST /admin/{projects,guide}/reorder` | editor, admin |
| Media | `GET/POST /admin/media`, `PATCH/DELETE /admin/media/{id}` | editor, admin |
| Inbox | `GET /admin/dashboard`, `GET/PATCH/DELETE /admin/messages[/{id}]` | editor, admin |
| Donations admin | `GET /admin/donations`, `/admin/donations/export.csv` | admin |
| Users | `GET/POST /admin/users`, `PATCH/DELETE /admin/users/{id}` | admin |

**Content:** every item has English fields and Tibetan ones (`title_bo`, `summary_bo`,
`body_bo`), a `draft`/`published` status and an optional cover image. Article HTML is
sanitised on save. Admin responses include `updated_by` (who saved it last); public ones don't.

- **News** has a `category` (`monastery-life`, `teachings`, `heritage`, `projects` or empty).
- **Events** have a `category` (`festival`, `prayer`, `observance`, `study` or empty) and
  need a Gregorian date (`start_at`, optional `end_at`), a Tibetan lunar date (`lunar_month`
  1–12, optional `lunar_day` and `lunar_day_end` 1–30, e.g. 28–29), or both. Without
  `start_at` the event is marked `date_tbc` ("Gregorian date to be confirmed") and counts as
  upcoming. `order=lunar` sorts the annual calendar by lunar month and day.
- **Projects** are ordered by `position` (drag-and-drop via `/admin/projects/reorder`).
- **Featured:** news, events and projects have `is_featured`. Only one item per type is
  featured; featuring a new one un-features the previous one.
- **Donations** can name a published project (`project_id`). Deleting the project keeps the
  donation and clears the link. Donors must confirm Indian citizenship (`indian_citizen`), and a
  PAN needs an address (80G). Refunds made in Razorpay are recorded in `refunded_paise` and
  taken off the totals; the status stays `paid`. With Resend set up, the donor gets a thank-you
  email and `NOTIFY_EMAIL` a notification. 80G receipts are not generated: use the CSV export.

**Images:** each upload is stored in R2 as the original plus WebP versions 400, 1200 and
2000 px wide. Uploads are limited to 15 MB. An image that is still in use can't be deleted
unless you pass `?force=true`.

### Notes for the admin frontend

- **Login:** the session is an httpOnly cookie, so send requests with
  `credentials: "include"`.
- **CSRF:** every `POST/PUT/PATCH/DELETE` to a logged-in route must send the header
  `X-Requested-With: kc-admin`.
- **Uploads:** send `multipart/form-data` to `POST /admin/media` with the field `file`
  (optional field: `alt`).

### Python Worker gotchas

- `nh3`, `argon2` and `Pillow` are imported inside functions, not at the top of the file.
  Workers forbid random numbers while the startup snapshot is taken.
- Outbound HTTP goes through `app/http.py`, which uses the Workers `fetch()`. `httpx` isn't
  available in the Worker.
