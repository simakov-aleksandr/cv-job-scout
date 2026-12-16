"""One run: collect vacancies, evaluate the new ones, archive the digest and send it (ADR 0003)."""

from collections import deque
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, time
from itertools import batched
from pathlib import Path

import httpx

from cv_job_scout.digest import Digest, build_digest
from cv_job_scout.duplicates import (
    DUPLICATE_WINDOW,
    as_offered,
    find_possible_duplicates,
)
from cv_job_scout.evaluation import Evaluation
from cv_job_scout.evaluator import EvaluationError, Evaluator, Stage
from cv_job_scout.hard_conditions import failed_condition
from cv_job_scout.models import Vacancy
from cv_job_scout.sources import adapters
from cv_job_scout.sources.config import Source, Sources
from cv_job_scout.store import Store, open_store
from cv_job_scout.telegram import TelegramBot, TelegramError
from cv_job_scout.workspace import Workspace

CONCURRENT_POLLS = 8


@dataclass(frozen=True)
class RunResult:
    run_id: int
    # The archived digest.
    digest_file: Path
    # What went wrong without stopping the run, one line each.
    failures: list[str]


def run(
    workspace: Workspace,
    http: httpx.Client,
    evaluator: Evaluator,
    now: Callable[[], datetime],
    bot: TelegramBot | None = None,
) -> RunResult:
    """Without a `bot` the digest is only archived."""
    with open_store(workspace.db_path) as store:
        run_id = store.open_run(now())
        try:
            failures = collect(workspace, store, run_id, http, now())
            failures += evaluate(workspace, store, run_id, evaluator, now())
            digest = build_digest(
                store.scored_since_last_digest(),
                store.reviewed_since_last_digest(),
                workspace.settings.digest,
            )
            # Archived first: a kill between the two repeats vacancies in the next digest, never loses them.
            digest_file = archive(workspace, run_id, digest, now())
            store.finish_run(run_id, digest.listed, now())
        except BaseException:
            store.fail_run(run_id, now())
            raise
    # The run is already recorded as done: a digest that does not reach the chat can be read in the archive.
    if bot:
        failures += send(bot, digest)
    return RunResult(run_id, digest_file, failures)


def collect(
    workspace: Workspace, store: Store, run_id: int, http: httpx.Client, now: datetime
) -> list[str]:
    """Poll the sources, add what is new and apply the hard conditions to everything in the queue.

    Returns the sources that failed, each with the reason.
    """
    failures: list[str] = []
    sources = due_sources(
        workspace.sources, store.polled_since(start_of_local_day(now))
    )
    with ThreadPoolExecutor(CONCURRENT_POLLS) as pool:
        polls = [
            pool.submit(adapters.fetch, http, source, workspace.settings.source_timeout)
            for source in sources
        ]
        for source, poll in zip(sources, polls, strict=True):
            try:
                listed = poll.result()
            except adapters.SourceError as error:
                store.add_failed_poll(run_id, source.name, str(error))
                failures.append(f"{source.name}: {error}")
                continue
            if not store.was_polled(source.name):
                listed = [baselined(vacancy) for vacancy in listed]
            store.add_poll(run_id, source.name, listed, now)
    # Vacancies left by earlier runs too: they have aged, and the candidate profile may have changed.
    to_check = deque([*store.awaiting_triage(), *store.awaiting_score()])
    while to_check:
        vacancy = to_check.popleft()
        if condition := failed_condition(vacancy, workspace.profile, now):
            # Its duplicates are on their own now, and may break a condition as well.
            to_check.extend(store.set_filtered(vacancy.key, condition))
    return failures


def due_sources(sources: Sources, polled_today: set[str]) -> list[Source]:
    """The enabled sources, without the daily ones an earlier run of the day has polled, even if the poll failed."""
    boards = [
        board
        for board in sources.board
        if board.enabled
        and not (board.frequency == "daily" and board.name in polled_today)
    ]
    aggregators = [
        aggregator for aggregator in sources.aggregator if aggregator.enabled
    ]
    return [*boards, *aggregators]


def start_of_local_day(now: datetime) -> datetime:
    return datetime.combine(now.astimezone().date(), time()).astimezone()


def baselined(vacancy: Vacancy) -> Vacancy:
    """A vacancy of a source's first poll: without a date there is no telling how old it is, so it counts as seen."""
    return (
        vacancy
        if vacancy.published_at
        else vacancy.model_copy(update={"status": "baseline"})
    )


def evaluate(
    workspace: Workspace, store: Store, run_id: int, evaluator: Evaluator, now: datetime
) -> list[str]:
    """Triage what waits for it, then score everything that passed, in this run or an earlier one.

    Each batch's results are stored as it returns. A failed batch leaves its vacancies in the queue for the next
    run. Returns the failed batches, each with the reason.
    """
    evaluation = Evaluation(workspace, evaluator, workspace.runs_dir / str(run_id))
    size = workspace.settings.batch_size

    queue = store.awaiting_triage()
    found = find_possible_duplicates(queue, store.judged(now - DUPLICATE_WINDOW))

    def triage(batch: Sequence[Vacancy]) -> None:
        # Read for each batch: the batches before it have added theirs.
        offered = as_offered(batch, found, store.summaries())
        store.add_triage_results(run_id, evaluation.triage(batch, offered))

    def score(batch: Sequence[Vacancy]) -> None:
        store.add_score_results(run_id, evaluation.score(batch))

    failures = in_batches("triage", triage, queue, size)
    return failures + in_batches("score", score, store.awaiting_score(), size)


def in_batches(
    stage: Stage,
    evaluate_batch: Callable[[Sequence[Vacancy]], None],
    vacancies: list[Vacancy],
    size: int,
) -> list[str]:
    """Returns the failed batches, each with the reason."""
    failures: list[str] = []
    for number, batch in enumerate(batched(vacancies, size, strict=False), start=1):
        try:
            evaluate_batch(batch)
        except EvaluationError as error:
            failures.append(f"{stage} batch {number}: {error}")
    return failures


def archive(workspace: Workspace, run_id: int, digest: Digest, now: datetime) -> Path:
    """Write the digest to `digests/`, named by the candidate's local time."""
    workspace.digests_dir.mkdir(exist_ok=True)
    path = workspace.digests_dir / f"{now.astimezone():%Y-%m-%d-%H%M}-run-{run_id}.md"
    path.write_text(digest.text, encoding="utf-8")
    return path


def send(bot: TelegramBot, digest: Digest) -> list[str]:
    """Returns why the digest was not sent in full, if it was not."""
    for sent, message in enumerate(digest.messages):
        try:
            bot.send(message)
        except TelegramError as error:
            arrived = (
                f" in full, {sent} of {len(digest.messages)} messages arrived"
                if sent
                else ""
            )
            return [f"digest not sent{arrived}: {error}"]
    return []
