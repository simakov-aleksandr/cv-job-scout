"""The workspace's SQLite database: vacancies with their statuses, which are the queue, and the runs' history."""

import json
import sqlite3
from collections.abc import Generator, Iterable
from contextlib import closing, contextmanager
from datetime import datetime
from importlib import resources
from pathlib import Path

from cv_job_scout.models import (
    HardCondition,
    Run,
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

    def finish_run(self, run_id: int, notified: list[str], now: datetime) -> None:
        """Close a run whose digest is archived. `notified` are the vacancies the digest lists."""
        with self._transaction():
            self._set_status("notified", notified)
            self._close_run(run_id, "done", now)

    def fail_run(self, run_id: int, now: datetime) -> None:
        self._close_run(run_id, "failed", now)

    def _close_run(self, run_id: int, status: RunStatus, now: datetime) -> None:
        self._connection.execute(
            "UPDATE runs SET status = ?, finished_at = ? WHERE id = ?",
            (status, now.isoformat(), run_id),
        )

    def runs(self) -> list[Run]:
        """Every run, oldest first."""
        return [
            Run.model_validate(dict(row))
            for row in self._connection.execute("SELECT * FROM runs ORDER BY id")
        ]

    def add_poll(
        self, run_id: int, source: str, listed: list[Vacancy], now: datetime
    ) -> None:
        """Record a successful poll. New vacancies are added with the status they come with."""
        with self._transaction():
            self._connection.execute(
                "INSERT INTO run_sources (run_id, source, fetched) VALUES (?, ?, ?)",
                (run_id, source, len(listed)),
            )
            self._connection.executemany(
                """
                INSERT INTO vacancies (key, source, url, company, title, roles, location, is_remote,
                                       workplace_type, published_at, text, salary, status, first_seen_at)
                VALUES (:key, :source, :url, :company, :title, :roles, :location, :is_remote,
                        :workplace_type, :published_at, :text, :salary, :status, :now)
                ON CONFLICT (key) DO NOTHING
                """,
                [vacancy_row(vacancy) | {"now": now.isoformat()} for vacancy in listed],
            )

    def add_failed_poll(self, run_id: int, source: str, error: str) -> None:
        self._connection.execute(
            "INSERT INTO run_sources (run_id, source, error) VALUES (?, ?, ?)",
            (run_id, source, error),
        )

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

    def set_filtered(self, key: str, condition: HardCondition) -> None:
        self._connection.execute(
            "UPDATE vacancies SET status = 'filtered', hard_condition = ? WHERE key = ?",
            (condition, key),
        )

    def add_triage_results(self, run_id: int, results: list[TriageResult]) -> None:
        with self._transaction():
            self._connection.executemany(
                "INSERT INTO triage_results (run_id, key, relevant, reason, summary) VALUES (?, ?, ?, ?, ?)",
                [
                    (run_id, result.key, result.relevant, result.reason, result.summary)
                    for result in results
                ],
            )
            self._set_status(
                "triaged", [result.key for result in results if result.relevant]
            )
            self._set_status(
                "triaged_out", [result.key for result in results if not result.relevant]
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

    def _vacancies(self, where: str) -> list[Vacancy]:
        rows = self._connection.execute(
            f"SELECT * FROM vacancies WHERE {where} ORDER BY first_seen_at, rowid"  # noqa: S608 - our own SQL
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
