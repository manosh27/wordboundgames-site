-- Launch-notification signups for The Last Lexicon.
-- Apply with: wrangler d1 execute wordbound-notify --remote --file=schema.sql
CREATE TABLE IF NOT EXISTS signups (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  name       TEXT    NOT NULL,
  email      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
  list       TEXT    NOT NULL DEFAULT 'last-lexicon-launch',
  created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  updated_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  notified_at TEXT   -- set when the launch email has gone out
);
