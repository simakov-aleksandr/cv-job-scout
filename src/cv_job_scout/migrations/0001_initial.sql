CREATE TABLE vacancies (
    key             TEXT PRIMARY KEY,
    source          TEXT NOT NULL,
    url             TEXT NOT NULL,
    company         TEXT NOT NULL,
    title           TEXT NOT NULL,
    location        TEXT,
    is_remote       INTEGER,
    workplace_type  TEXT,
    published_at    TEXT,
    text            TEXT NOT NULL,
    -- JSON, when the source states one.
    salary          TEXT,
    status          TEXT NOT NULL,
    -- The hard condition that dropped the vacancy.
    hard_condition  TEXT,
    first_seen_at   TEXT NOT NULL
);

CREATE INDEX vacancies_by_status ON vacancies (status);

CREATE TABLE runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL
);

-- One row per source polled in a run: how many vacancies it listed, or why it failed.
CREATE TABLE run_sources (
    run_id  INTEGER NOT NULL REFERENCES runs (id),
    source  TEXT NOT NULL,
    fetched INTEGER,
    error   TEXT,
    PRIMARY KEY (run_id, source)
);

CREATE TABLE triage_results (
    run_id   INTEGER NOT NULL REFERENCES runs (id),
    key      TEXT NOT NULL REFERENCES vacancies (key),
    relevant INTEGER NOT NULL,
    -- The id of the rejection reason, when not relevant.
    reason   TEXT,
    summary  TEXT NOT NULL,
    PRIMARY KEY (run_id, key)
);

CREATE TABLE score_results (
    run_id    INTEGER NOT NULL REFERENCES runs (id),
    key       TEXT NOT NULL REFERENCES vacancies (key),
    score     INTEGER NOT NULL,
    -- JSON, as are gaps and flags.
    rubric    TEXT NOT NULL,
    resume    TEXT NOT NULL,
    rationale TEXT NOT NULL,
    gaps      TEXT NOT NULL,
    flags     TEXT NOT NULL,
    PRIMARY KEY (run_id, key)
);
