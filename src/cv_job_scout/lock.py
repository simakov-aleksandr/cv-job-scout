"""Keeps a second run out of a workspace whose queue a run is working on."""

import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path


class RunInProgressError(Exception):
    """Another run holds the workspace's lock."""


@contextmanager
def run_lock(path: Path) -> Generator[None]:
    """Hold the lock file at `path`. Raises RunInProgressError at once when another run has it.

    The file is an empty SQLite database in an exclusive transaction: a lock that works the same on every platform
    and that the system takes off when the process dies, however it dies. The file itself stays.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=0, autocommit=True)) as connection:
        try:
            connection.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                raise
            raise RunInProgressError(
                "another run is going in this workspace"
            ) from error
        yield
