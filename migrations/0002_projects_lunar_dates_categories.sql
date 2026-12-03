-- Projects, Tibetan lunar dates for events, categories, featured items and "last edited by".
-- Apply with:  npx wrangler d1 migrations apply karshachamling --local   (or --remote)

-- ---------- Events: start_at becomes optional, lunar dates + category + featured ----------
-- SQLite cannot drop NOT NULL in place, so the table is rebuilt. No table references events.

CREATE TABLE events_new (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    title_bo TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    summary_bo TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    body_bo TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published')),
    cover_image_id INTEGER REFERENCES media (id) ON DELETE SET NULL,
    category TEXT NOT NULL DEFAULT '',
    is_featured INTEGER NOT NULL DEFAULT 0,
    start_at TEXT, -- NULL while the Gregorian date is not known
    end_at TEXT,
    date_tbc INTEGER NOT NULL DEFAULT 0, -- show "Gregorian date to be confirmed"
    lunar_month INTEGER CHECK (lunar_month BETWEEN 1 AND 12),
    lunar_day INTEGER CHECK (lunar_day BETWEEN 1 AND 30),
    lunar_day_end INTEGER CHECK (lunar_day_end BETWEEN 1 AND 30), -- e.g. 28–29
    location TEXT NOT NULL DEFAULT '',
    location_bo TEXT NOT NULL DEFAULT '',
    updated_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

INSERT INTO events_new (
    id, slug, title, title_bo, summary, summary_bo, body, body_bo, status, cover_image_id,
    start_at, end_at, location, location_bo, created_at, updated_at
)
SELECT
    id, slug, title, title_bo, summary, summary_bo, body, body_bo, status, cover_image_id,
    start_at, end_at, location, location_bo, created_at, updated_at
FROM events;

DROP TABLE events;
ALTER TABLE events_new RENAME TO events;
CREATE INDEX ix_events_status_start ON events (status, start_at);
CREATE INDEX ix_events_lunar ON events (lunar_month, lunar_day);
CREATE INDEX ix_events_category ON events (category);

-- ---------- News: category + featured ----------

ALTER TABLE news ADD COLUMN category TEXT NOT NULL DEFAULT '';
ALTER TABLE news ADD COLUMN is_featured INTEGER NOT NULL DEFAULT 0;
ALTER TABLE news ADD COLUMN updated_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL;
CREATE INDEX ix_news_category ON news (category);

-- ---------- Guide and pages: last edited by ----------

ALTER TABLE guide_sections ADD COLUMN updated_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL;
ALTER TABLE pages ADD COLUMN updated_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL;

-- ---------- Projects ----------

CREATE TABLE projects (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    title_bo TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    summary_bo TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    body_bo TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published')),
    cover_image_id INTEGER REFERENCES media (id) ON DELETE SET NULL,
    is_featured INTEGER NOT NULL DEFAULT 0, -- the current appeal, shown first
    position INTEGER NOT NULL DEFAULT 0,
    updated_by_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX ix_projects_position ON projects (position);

-- ---------- Donations can be given to a project ----------

ALTER TABLE donations ADD COLUMN project_id INTEGER REFERENCES projects (id) ON DELETE SET NULL;
CREATE INDEX ix_donations_project ON donations (project_id);
