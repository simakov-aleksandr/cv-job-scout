"""The workspace's SQLite database: vacancies with their statuses, which are the queue, and the runs' history."""

import json
import sqlite3
from collections.abc import Generator, Iterable, Sequence
from contextlib import closing, contextmanager
from datetime import datetime
from importlib import resources
from pathlib import Path

from cv_job_scout.models import (
    HardCondition,
    Post,
    PostOutcome,
    Run,
    RunMetrics,
    RunStatus,
    ScoredVacancy,
    ScoreResult,
    TriageResult,
    Vacancy,
    VacancyStatus,
)

# A digest covers what happened since the last finished run: a run is done once its digest is archived, so results
# of a run that died before that are not lost.
SINCE_LAST_DIGEST = (
    "run_id > (SELECT coalesce(max(id), 0) FROM runs WHERE status = 'done')"
)

QUEUED: frozenset[VacancyStatus] = frozenset({"new", "carried_over", "triaged"})

# Vacancies that are written anew when a source lists them changed: queued, dropped and duplicates.
REFRESHED: frozenset[VacancyStatus] = frozenset(
    {*QUEUED, "filtered", "triaged_out", "duplicate"}
)

# What a hard condition or triage may decide by, besides the publication date.
DECISION_FIELDS = (
    "title",
    "roles",
    "company",
    "location",
    "is_remote",
    "workplace_type",
    "salary",
)


class Store:
    """Each method that writes is one transaction: a killed run leaves every vacancy in a status the next run knows."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def open_run(self, now: datetime) -> int:
        """Start a run. One that is still running was killed before it could close, and is marked abandoned."""
        self._connection.execute(
            "UPDATE runs SET status = 'abandoned' WHERE status = 'running'"
        )
        cursor = self._connection.execute(
            "INSERT INTO runs (started_at, status) VALUES (?, 'running')",
            (now.isoformat(),),
        )
        assert cursor.lastrowid is not None  # noqa: S101 - an INSERT always sets it
        return cursor.lastrowid

    def finish_run(
        self, run_id: int, notified: list[str], metrics: RunMetrics, now: datetime
    ) -> None:
        """Close a run whose digest is archived. `notified` are the vacancies the digest lists."""
        with self._transaction():
            self._set_status("notified", notified)
            self._close_run(run_id, "done", metrics, now)

    def fail_run(self, run_id: int, metrics: RunMetrics, now: datetime) -> None:
        self._close_run(run_id, "failed", metrics, now)

    def _close_run(
        self, run_id: int, status: RunStatus, metrics: RunMetrics, now: datetime
    ) -> None:
        self._connection.execute(
            "UPDATE runs SET status = ?, finished_at = ?, metrics = ? WHERE id = ?",
            (status, now.isoformat(), metrics.model_dump_json(), run_id),
        )

    def runs(self) -> list[Run]:
        """Every run, oldest first."""
        return [
            Run.model_validate(
                dict(row)
                | {"metrics": json.loads(row["metrics"]) if row["metrics"] else None}
            )
            for row in self._connection.execute("SELECT * FROM runs ORDER BY id")
        ]

    def add_poll(
        self, run_id: int, source: str, listed: list[Vacancy], now: datetime
    ) -> int:
        """Record a successful poll. New vacancies are added with the status they come with.

        A vacancy that is queued, dropped or a duplicate is written anew when its decision fields have changed.
        A dropped one or a duplicate is also new again. Returns how many vacancies joined the queue.
        """
        with self._transaction():
            self._add_source(run_id, source, len(listed))
            return self._add_listed(listed, now)

    def _add_source(self, run_id: int, source: str, fetched: int) -> None:
        self._connection.execute(
            "INSERT INTO run_sources (run_id, source, fetched) VALUES (?, ?, ?)",
            (run_id, source, fetched),
        )

    def _add_listed(self, listed: Iterable[Vacancy], now: datetime) -> int:
        by_key: dict[str, Vacancy] = {}
        for vacancy in listed:
            # Of two entries with one key the first counts: the other would look like a change in every run.
            by_key.setdefault(vacancy.key, vacancy)
        known = {key: self.vacancy(key) for key in by_key}
        self._connection.executemany(
            """
            INSERT INTO vacancies (key, source, url, company, title, roles, location, is_remote,
                                   workplace_type, published_at, text, salary, status, first_seen_at,
                                   last_listed_at)
            VALUES (:key, :source, :url, :company, :title, :roles, :location, :is_remote,
                    :workplace_type, :published_at, :text, :salary, :status, :now, :now)
            ON CONFLICT (key) DO UPDATE SET last_listed_at = :now
            """,
            [
                vacancy_row(vacancy) | {"now": now.isoformat()}
                for vacancy in by_key.values()
            ],
        )
        joined = 0
        for vacancy in by_key.values():
            stored = known[vacancy.key]
            if stored is None:
                joined += vacancy.status == "new"
            # Whatever source found it first. One that has closed meanwhile stays as it was decided.
            elif (
                stored.status in REFRESHED
                and vacancy.status != "closed"
                and has_changed(stored, vacancy)
            ):
                self._refresh(stored, vacancy)
                joined += stored.status not in QUEUED
        return joined

    def _refresh(self, stored: Vacancy, listed: Vacancy) -> None:
        """Replace what is stored with what the source lists now. A vacancy out of the queue goes back to triage."""
        is_queued = stored.status in QUEUED
        published = [v.published_at for v in (stored, listed) if v.published_at]
        # A date that moved back or went missing is no news: the latest one known stays.
        fresh = listed.model_copy(
            update={
                "published_at": max(published, default=None),
                "status": stored.status if is_queued else "new",
            }
        )
        self._connection.execute(
            """
            UPDATE vacancies
            SET url = :url, company = :company, title = :title, roles = :roles, location = :location,
                is_remote = :is_remote, workplace_type = :workplace_type, published_at = :published_at,
                text = :text, salary = :salary, status = :status, hard_condition = NULL, duplicate_of = NULL
            WHERE key = :key
            """,
            vacancy_row(fresh),
        )

    def add_posts(self, run_id: int, source: str, posts: Sequence[Post]) -> None:
        """Record a successful poll of a channel. The posts not met before wait to be parsed."""
        with self._transaction():
            self._add_source(run_id, source, len(posts))
            self._connection.executemany(
                """
                INSERT INTO posts (key, source, url, published_at, text, links)
                VALUES (:key, :source, :url, :published_at, :text, :links)
                ON CONFLICT (key) DO NOTHING
                """,
                [
                    post.model_dump(mode="json")
                    | {
                        "links": json.dumps(
                            [link.model_dump() for link in post.links],
                            ensure_ascii=False,
                        )
                    }
                    for post in posts
                ],
            )

    def unparsed_posts(self) -> list[Post]:
        rows = self._connection.execute(
            "SELECT * FROM posts WHERE run_id IS NULL ORDER BY rowid"
        )
        return [
            Post.model_validate(dict(row) | {"links": json.loads(row["links"])})
            for row in rows
        ]

    def vacancy(self, key: str) -> Vacancy | None:
        return next(iter(self._vacancies("key = ?", key)), None)

    def add_parsed_post(
        self, run_id: int, post: Post, outcome: PostOutcome, now: datetime
    ) -> int:
        """Record a post with the vacancies it gave, as `add_poll` does."""
        with self._transaction():
            joined = self._add_listed(outcome.vacancies, now)
            self._connection.executemany(
                "UPDATE vacancies SET last_listed_at = ? WHERE key = ?",
                [(now.isoformat(), key) for key in outcome.seen],
            )
            self._connection.execute(
                "UPDATE posts SET run_id = ?, unread_links = ? WHERE key = ?",
                (run_id, outcome.unread_links, post.key),
            )
        return joined

    def unread_links_since_last_digest(self) -> dict[str, int]:
        """How many links to vacancies could not be read, by channel."""
        rows = self._connection.execute(
            f"""
            SELECT source, sum(unread_links) AS unread FROM posts
            WHERE unread_links > 0 AND {SINCE_LAST_DIGEST} GROUP BY source ORDER BY source
            """  # noqa: S608 - our own SQL
        )
        return {row["source"]: row["unread"] for row in rows}

    def add_failed_poll(self, run_id: int, source: str, error: str) -> None:
        self._connection.execute(
            "INSERT INTO run_sources (run_id, source, error) VALUES (?, ?, ?)",
            (run_id, source, error),
        )

    def broken_sources(self, run_id: int, after: int) -> dict[str, int]:
        """The sources whose polls failed or listed nothing at least `after` times in a row, up to this run's.

        Each with how many times. Only those the run polled: a run that skips a source says nothing about it.
        """
        rows = self._connection.execute(
            """
            SELECT source, count(*) AS polls
            FROM run_sources JOIN (
                SELECT source, max(run_id) AS last_polled,
                       coalesce(max(run_id) FILTER (WHERE fetched > 0), 0) AS last_read
                FROM run_sources GROUP BY source
            ) USING (source)
            WHERE last_polled = ? AND run_id > last_read
            GROUP BY source HAVING count(*) >= ? ORDER BY source
            """,
            (run_id, after),
        )
        return {row["source"]: row["polls"] for row in rows}

    def was_polled(self, source: str) -> bool:
        """Whether any run has read the source without an error."""
        row = self._connection.execute(
            "SELECT 1 FROM run_sources WHERE source = ? AND error IS NULL LIMIT 1",
            (source,),
        ).fetchone()
        return row is not None

    def polled_since(self, since: datetime) -> set[str]:
        """The sources that runs started since then polled, with or without an error."""
        rows = self._connection.execute(
            """
            SELECT DISTINCT source FROM run_sources JOIN runs ON runs.id = run_id
            WHERE datetime(started_at) >= datetime(?)
            """,
            (since.isoformat(),),
        )
        return {row["source"] for row in rows}

    def vacancies(self) -> list[Vacancy]:
        """Every vacancy, in the order found."""
        return self._vacancies("TRUE")

    def awaiting_triage(self) -> list[Vacancy]:
        return self._vacancies("status IN ('new', 'carried_over')")

    def carry_over_beyond(self, cap: int) -> set[str]:
        """Leave `cap` of the vacancies awaiting triage to this run and carry the rest over. Returns the rest's keys.

        Those carried over before stay first, then the new ones, each group freshest first. A vacancy without a date
        is as fresh as when it was found.
        """
        rows = self._connection.execute(
            """
            UPDATE vacancies SET status = 'carried_over' WHERE key IN (
                SELECT key FROM vacancies WHERE status IN ('new', 'carried_over')
                ORDER BY status = 'carried_over' DESC,
                         julianday(coalesce(published_at, first_seen_at)) DESC, rowid
                LIMIT -1 OFFSET ?
            ) RETURNING key
            """,
            (cap,),
        ).fetchall()
        return {row["key"] for row in rows}

    def found_since(self, status: VacancyStatus, since: datetime) -> list[Vacancy]:
        """The vacancies with the status that were first found since then."""
        return self._vacancies(
            "status = ? AND datetime(first_seen_at) >= datetime(?)",
            status,
            since.isoformat(),
        )

    def carry_over(self, keys: Iterable[str]) -> None:
        """Put dropped vacancies back in the queue, ahead of the new ones."""
        with self._transaction():
            self._connection.executemany(
                "UPDATE vacancies SET status = 'carried_over', hard_condition = NULL WHERE key = ?",
                [(key,) for key in keys],
            )

    def judged(self, listed_since: datetime) -> list[Vacancy]:
        """The vacancies a model judged or the candidate saw: the ones a new vacancy may be a duplicate of.

        Only those a source has listed since then.

        Not the ones code dropped, so a vacancy republished after an earlier one was too old is evaluated on its own.
        """
        return self._vacancies(
            "status IN ('triaged_out', 'triaged', 'scored', 'notified') AND datetime(last_listed_at) >= datetime(?)",
            listed_since.isoformat(),
        )

    def summaries(self) -> dict[str, str]:
        """Triage's latest summary of each vacancy, by key. One that waits for triage again has none: it or the candidate profile has changed."""
        rows = self._connection.execute(
            """
            SELECT key, triage_results.summary FROM triage_results JOIN vacancies USING (key)
            WHERE status NOT IN ('new', 'carried_over') ORDER BY run_id
            """
        )
        return {row["key"]: row["summary"] for row in rows}

    def set_filtered(self, key: str, condition: HardCondition) -> list[Vacancy]:
        """Drop a vacancy by a hard condition. Its duplicates must not be lost with it: they are new again.

        Returns them.
        """
        with self._transaction():
            self._connection.execute(
                "UPDATE vacancies SET status = 'filtered', hard_condition = ? WHERE key = ?",
                (condition, key),
            )
            rows = self._connection.execute(
                """
                UPDATE vacancies SET status = 'new', duplicate_of = NULL
                WHERE duplicate_of = ? AND status = 'duplicate' RETURNING *
                """,
                (key,),
            ).fetchall()
        return [vacancy_from_row(row) for row in rows]

    def add_triage_results(self, run_id: int, results: list[TriageResult]) -> None:
        with self._transaction():
            self._connection.executemany(
                "INSERT INTO triage_results (run_id, key, relevant, reason, summary) VALUES (?, ?, ?, ?, ?)",
                [
                    (run_id, result.key, result.relevant, result.reason, result.summary)
                    for result in results
                ],
            )
            self._connection.executemany(
                "UPDATE vacancies SET status = ?, duplicate_of = ? WHERE key = ?",
                [
                    (result.status, result.duplicate_of, result.key)
                    for result in results
                ],
            )

    def awaiting_score(self) -> list[Vacancy]:
        return self._vacancies("status = 'triaged'")

    def add_score_results(self, run_id: int, results: list[ScoreResult]) -> None:
        with self._transaction():
            self._connection.executemany(
                """
                INSERT INTO score_results (run_id, key, score, rubric, resume, rationale, gaps, flags)
                VALUES (:run_id, :key, :score, :rubric, :resume, :rationale, :gaps, :flags)
                """,
                [
                    {
                        "run_id": run_id,
                        "key": result.key,
                        "score": result.score,
                        "rubric": result.rubric.model_dump_json(),
                        "resume": result.resume,
                        "rationale": result.rationale,
                        "gaps": json.dumps(result.gaps, ensure_ascii=False),
                        "flags": json.dumps(result.flags, ensure_ascii=False),
                    }
                    for result in results
                ],
            )
            self._set_status("scored", [result.key for result in results])

    def scored_since_last_digest(self) -> list[ScoredVacancy]:
        rows = self._connection.execute(
            f"""
            SELECT score_results.* FROM score_results JOIN vacancies USING (key)
            WHERE status = 'scored' AND {SINCE_LAST_DIGEST} ORDER BY run_id, score_results.rowid
            """  # noqa: S608 - our own SQL
        ).fetchall()
        vacancies = {
            vacancy.key: vacancy for vacancy in self._vacancies("status = 'scored'")
        }
        return [
            ScoredVacancy(
                vacancy=vacancies[row["key"]],
                result=ScoreResult(
                    key=row["key"],
                    rubric=json.loads(row["rubric"]),
                    resume=row["resume"],
                    rationale=row["rationale"],
                    gaps=json.loads(row["gaps"]),
                    flags=json.loads(row["flags"]),
                ),
            )
            for row in rows
        ]

    def reviewed_since_last_digest(self) -> int:
        """How many vacancies the models looked at."""
        return self._connection.execute(
            f"""
            SELECT count(*) FROM (
                SELECT key FROM triage_results WHERE {SINCE_LAST_DIGEST}
                UNION SELECT key FROM score_results WHERE {SINCE_LAST_DIGEST}
            )
            """  # noqa: S608 - our own SQL
        ).fetchone()[0]

    def _set_status(self, status: VacancyStatus, keys: Iterable[str]) -> None:
        self._connection.executemany(
            "UPDATE vacancies SET status = ? WHERE key = ?",
            [(status, key) for key in keys],
        )

    def _vacancies(self, where: str, *parameters: str) -> list[Vacancy]:
        rows = self._connection.execute(
            f"SELECT * FROM vacancies WHERE {where} ORDER BY first_seen_at, rowid",  # noqa: S608 - our own SQL
            parameters,
        )
        return [vacancy_from_row(row) for row in rows]

    @contextmanager
    def _transaction(self) -> Generator[None]:
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._connection.execute("ROLLBACK")
            raise
        self._connection.execute("COMMIT")


def has_changed(stored: Vacancy, listed: Vacancy) -> bool:
    """Whether a decision field differs. The text alone is no change, and a date counts only when it moved forward."""
    return any(
        getattr(stored, field) != getattr(listed, field) for field in DECISION_FIELDS
    ) or bool(
        stored.published_at
        and listed.published_at
        and listed.published_at > stored.published_at
    )


def vacancy_row(vacancy: Vacancy) -> dict[str, object]:
    published, salary = vacancy.published_at, vacancy.salary
    return vacancy.model_dump() | {
        "roles": json.dumps(vacancy.roles, ensure_ascii=False),
        "published_at": published.isoformat() if published else None,
        "salary": salary.model_dump_json() if salary else None,
    }


def vacancy_from_row(row: sqlite3.Row) -> Vacancy:
    salary = json.loads(row["salary"]) if row["salary"] else None
    return Vacancy.model_validate(
        dict(row) | {"roles": json.loads(row["roles"]), "salary": salary}
    )


@contextmanager
def open_store(path: Path) -> Generator[Store]:
    """Open the database, created on first use and migrated to the current schema."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, autocommit=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        migrate(connection)
        yield Store(connection)


def migrate(connection: sqlite3.Connection) -> None:
    """Apply the numbered steps of `migrations/` the database has not had yet, each in its own transaction."""
    applied = connection.execute("PRAGMA user_version").fetchone()[0]
    steps = sorted(
        (resources.files("cv_job_scout") / "migrations").iterdir(),
        key=lambda step: step.name,
    )
    for step in steps:
        number = int(step.name.split("_")[0])
        if number > applied:
            sql = step.read_text(encoding="utf-8")
            connection.executescript(
                f"BEGIN;\n{sql}\nPRAGMA user_version = {number};\nCOMMIT;"
            )
