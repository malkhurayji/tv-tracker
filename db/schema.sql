-- Local TV Time replacement -- application schema (SQLite).
-- Loaded only by Stage 4 of the importer, against an approved review file.
-- See build spec section 6 for the source design; deviations noted inline.

PRAGMA foreign_keys = ON;

CREATE TABLE show (
    id            INTEGER PRIMARY KEY,
    tmdb_id       INTEGER UNIQUE,           -- NULL until Stage 2 resolves it
    tvdb_id       INTEGER UNIQUE,           -- the export's join key; persisted forever, see spec 3.
                                             -- NULL for shows added later via TMDB search, which
                                             -- never had a TVDB id to begin with (SQLite allows
                                             -- multiple NULLs under UNIQUE, so this doesn't collide)
    title         TEXT NOT NULL,
    status        TEXT,                     -- TMDB status string (Returning Series, Ended, ...)
    first_aired   TEXT,                     -- ISO date
    poster_path   TEXT,
    runtime       INTEGER,                  -- typical episode runtime, minutes
    is_anime      INTEGER NOT NULL DEFAULT 0,
    genres        TEXT,                     -- comma-separated TMDB genre names, for Stats breakdowns
    resolution_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (resolution_status IN ('pending', 'resolved', 'failed', 'manual_review')),
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE episode (
    id              INTEGER PRIMARY KEY,
    show_id         INTEGER NOT NULL REFERENCES show(id) ON DELETE CASCADE,
    tvdb_episode_id INTEGER UNIQUE,          -- join key back to the export; NULL for TMDB-only episodes added later
    tmdb_episode_id INTEGER,
    season_number   INTEGER NOT NULL,
    episode_number  INTEGER NOT NULL,
    absolute_number INTEGER,
    title           TEXT,
    air_date        TEXT,
    runtime         INTEGER,
    is_special      INTEGER NOT NULL DEFAULT 0,
    UNIQUE (show_id, season_number, episode_number)
);

CREATE TABLE movie (
    id            INTEGER PRIMARY KEY,
    tmdb_id       INTEGER UNIQUE,
    title         TEXT NOT NULL,
    release_date  TEXT,
    runtime       INTEGER,
    poster_path   TEXT,
    genres        TEXT,                     -- comma-separated TMDB genre names, for Stats breakdowns
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE watch (
    id            INTEGER PRIMARY KEY,
    episode_id    INTEGER REFERENCES episode(id) ON DELETE CASCADE,
    movie_id      INTEGER REFERENCES movie(id) ON DELETE CASCADE,
    watched_at    TEXT NOT NULL,             -- ISO datetime
    rewatch_index INTEGER NOT NULL DEFAULT 0,-- 0 = first watch, 1+ = subsequent rewatches
    source        TEXT,                      -- import provenance ('v1'|'v2'|'rewatched_episode.csv'|'manual')
    CHECK ((episode_id IS NULL) <> (movie_id IS NULL))
);

CREATE TABLE follow (
    show_id              INTEGER PRIMARY KEY REFERENCES show(id) ON DELETE CASCADE,
    followed_at           TEXT,
    is_archived           INTEGER NOT NULL DEFAULT 0,
    is_for_later          INTEGER NOT NULL DEFAULT 0,
    notification_enabled  INTEGER NOT NULL DEFAULT 1
);

-- Dormant: imported but not surfaced in the UI (spec section 2/6).
CREATE TABLE rating (
    id           INTEGER PRIMARY KEY,
    entity_type  TEXT NOT NULL CHECK (entity_type IN ('show', 'episode')),
    entity_id    INTEGER NOT NULL,           -- local show.id or episode.id
    value        REAL NOT NULL
);

CREATE TABLE setting (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX idx_watch_watched_at   ON watch(watched_at);
CREATE INDEX idx_watch_episode_id   ON watch(episode_id);
CREATE INDEX idx_watch_movie_id     ON watch(movie_id);
CREATE INDEX idx_episode_show_id    ON episode(show_id);
CREATE INDEX idx_episode_air_date   ON episode(air_date);
