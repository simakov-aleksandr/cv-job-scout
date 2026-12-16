-- Posts of Telegram channels, kept until the model has parsed them: a channel's preview shows only its latest posts.
CREATE TABLE posts (
    key          TEXT PRIMARY KEY,
    source       TEXT NOT NULL,
    url          TEXT NOT NULL,
    published_at TEXT,
    text         TEXT NOT NULL,
    -- A JSON list of the links to vacancies.
    links        TEXT NOT NULL,
    -- The run that parsed the post. Empty while it waits.
    run_id       INTEGER REFERENCES runs (id),
    -- How many of its links to vacancies could not be read.
    unread_links INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX posts_by_run ON posts (run_id);
