-- When a source last listed the vacancy. For the ones found before this step, when they were found.
ALTER TABLE vacancies ADD COLUMN last_listed_at TEXT NOT NULL DEFAULT '';
UPDATE vacancies SET last_listed_at = first_seen_at;
