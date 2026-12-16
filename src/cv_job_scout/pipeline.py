"""One run: collect vacancies, evaluate the new ones, archive the digest and send it (ADR 0003)."""

from collections import deque
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path

import httpx

from cv_job_scout.batches import BatchCall, BatchRunner
from cv_job_scout.digest import Digest, ServiceBlock, build_digest, select
from cv_job_scout.duplicates import (
    DUPLICATE_WINDOW,
    as_offered,
    find_possible_duplicates,
    with_similar_together,
)
from cv_job_scout.evaluation import Evaluation
from cv_job_scout.evaluator import Evaluator
from cv_job_scout.hard_conditions import failed_condition, is_too_old
from cv_job_scout.lock import run_lock
from cv_job_scout.metrics import alerts
from cv_job_scout.models import (
    Post,
    PostResult,
    RunMetrics,
    ScoreResult,
    TriageResult,
    Vacancy,
)
from cv_job_scout.posts import read_links
from cv_job_scout.sources import adapters
from cv_job_scout.sources.config import Sources, VacancySource
from cv_job_scout.sources.original_vacancy import OriginalVacancies
from cv_job_scout.store import Store, open_store
from cv_job_scout.telegram import TelegramBot, TelegramError
from cv_job_scout.usage import ModelUsage, sum_by_model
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
    """Without a `bot` the digest is only archived.

    Raises RunInProgressError, with nothing done, when another run is going in the workspace.
    """
    with run_lock(workspace.lock_path), open_store(workspace.db_path) as store:
        run_id = store.open_run(now())
        metrics = RunMetrics()
        spent: list[ModelUsage] = []
        try:
            settings = workspace.settings
            evaluation = Evaluation(
                workspace, evaluator, workspace.runs_dir / str(run_id), spent
            )
            runner = BatchRunner(settings.batch_size, settings.concurrency)
            failed_sources = collect(workspace, store, run_id, http, metrics, now())
            failed_batches = parse_posts(
                workspace, store, run_id, http, evaluation, runner, metrics, now()
            )
            apply_hard_conditions(workspace, store, metrics, now())
            failed_batches += evaluate(
                store,
                run_id,
                evaluation,
                runner,
                settings.max_candidates,
                metrics,
                now(),
            )
            selection = select(store.scored_since_last_digest(), settings.digest)
            metrics.notified = len(selection.listed)
            metrics.usage = sum_by_model(spent)
            service = ServiceBlock(
                failed_sources=failed_sources,
                broken_sources=store.broken_sources(run_id, settings.broken_after),
                unread_links=store.unread_links_since_last_digest(),
                failed_batches=failed_batches,
                limit_reason=runner.limit_reason,
                waiting=len(store.awaiting_triage()) + len(store.awaiting_score()),
                alerts=alerts(store.runs(), metrics, settings.alerts),
            )
            digest = build_digest(
                selection, store.reviewed_since_last_digest(), service
            )
            # Archived first: a kill between the two repeats vacancies in the next digest, never loses them.
            digest_file = archive(workspace, run_id, digest, now())
            store.finish_run(run_id, digest.listed, metrics, now())
        except BaseException:
            metrics.usage = sum_by_model(spent)
            # Whatever it was going to list waits for the next digest.
            metrics.notified = 0
            store.fail_run(run_id, metrics, now())
            raise
    failures = [*failed_sources, *failed_batches]
    if runner.limit_reason:
        failures.append(f"model calls stopped: {runner.limit_reason}")
    # The run is already recorded as done: a digest that does not reach the chat can be read in the archive.
    if bot:
        failures += send(bot, digest)
    return RunResult(run_id, digest_file, failures)


def collect(
    workspace: Workspace,
    store: Store,
    run_id: int,
    http: httpx.Client,
    metrics: RunMetrics,
    now: datetime,
) -> list[str]:
    """Poll the sources and add the vacancies and the Telegram posts that are new.

    Returns the sources that failed, each with the reason.
    """
    failures: list[str] = []
    sources = due_sources(
        workspace.sources, store.polled_since(start_of_local_day(now))
    )
    channels = [channel for channel in workspace.sources.telegram if channel.enabled]
    timeout = workspace.settings.source_timeout

    def answer[Item](name: str, poll: Future[list[Item]]) -> list[Item] | None:
        try:
            return poll.result()
        except adapters.SourceError as error:
            store.add_failed_poll(run_id, name, str(error))
            failures.append(f"{name}: {error}")
            return None

    with ThreadPoolExecutor(CONCURRENT_POLLS) as pool:
        polls = [
            (source.name, pool.submit(adapters.fetch, http, source, timeout))
            for source in sources
        ]
        channel_polls = [
            (channel.name, pool.submit(adapters.fetch_posts, http, channel, timeout))
            for channel in channels
        ]
        for name, poll in polls:
            if (listed := answer(name, poll)) is None:
                continue
            if not store.was_polled(name):
                listed = [baselined(vacancy) for vacancy in listed]
            metrics.collected += store.add_poll(run_id, name, listed, now)
        for name, channel_poll in channel_polls:
            if (posts := answer(name, channel_poll)) is not None:
                store.add_posts(run_id, name, posts)
    return failures


def parse_posts(
    workspace: Workspace,
    store: Store,
    run_id: int,
    http: httpx.Client,
    evaluation: Evaluation,
    runner: BatchRunner,
    metrics: RunMetrics,
    now: datetime,
) -> list[str]:
    """Turn the waiting posts into vacancies and read the original vacancies they link to.

    Posts older than the oldest vacancy the candidate accepts are left alone. Each post is stored once its links
    are read. A failed batch leaves its posts waiting for the next run. Returns the failed batches, each with the
    reason.
    """
    conditions = workspace.profile.hard_conditions
    queue = [
        post
        for post in store.unparsed_posts()
        if not is_too_old(post.published_at, conditions, now)
    ]
    original_vacancies = OriginalVacancies(
        http, workspace.sources.board, workspace.settings.source_timeout
    )

    def parse(batch: Sequence[Post]) -> BatchCall[PostResult]:
        return lambda name: evaluation.parse_posts(name, batch)

    def record(results: Sequence[PostResult]) -> None:
        parsed = {result.key: result.vacancies for result in results}
        # In the order posted, whatever the order of the answer.
        for post in queue:
            if post.key in parsed:
                outcome = read_links(
                    post, parsed[post.key], original_vacancies, store.vacancy
                )
                metrics.collected += store.add_parsed_post(run_id, post, outcome, now)

    return runner.run("posts", queue, parse, record)


def apply_hard_conditions(
    workspace: Workspace, store: Store, metrics: RunMetrics, now: datetime
) -> None:
    """Drop what breaks a hard condition from everything in the queue."""
    # Vacancies left by earlier runs too: they have aged, and the candidate profile may have changed.
    to_check = deque([*store.awaiting_triage(), *store.awaiting_score()])
    while to_check:
        vacancy = to_check.popleft()
        if condition := failed_condition(vacancy, workspace.profile, now):
            # Its duplicates are on their own now, and may break a condition as well.
            to_check.extend(store.set_filtered(vacancy.key, condition))
            metrics.filtered[condition] += 1


def due_sources(sources: Sources, polled_today: set[str]) -> list[VacancySource]:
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
    store: Store,
    run_id: int,
    evaluation: Evaluation,
    runner: BatchRunner,
    cap: int,
    metrics: RunMetrics,
    now: datetime,
) -> list[str]:
    """Triage what waits for it, then score everything that passed, in this run or an earlier one.

    At most `cap` vacancies go to triage, the rest are carried over. Each batch's results are stored as it returns.
    A failed batch leaves its vacancies in the queue for the next run. Returns the failed batches, each with the
    reason.
    """
    waiting = store.awaiting_triage()
    carried_over = store.carry_over_beyond(cap)
    # In the order found: a possible duplicate is an earlier vacancy.
    queue = [vacancy for vacancy in waiting if vacancy.key not in carried_over]
    found = find_possible_duplicates(queue, store.judged(now - DUPLICATE_WINDOW))

    def triage(batch: Sequence[Vacancy]) -> BatchCall[TriageResult]:
        # Read for each batch: the ones that have returned by now have added theirs.
        offered = as_offered(batch, found, store.summaries())
        return lambda name: evaluation.triage(name, batch, offered)

    def score(batch: Sequence[Vacancy]) -> BatchCall[ScoreResult]:
        return lambda name: evaluation.score(name, batch)

    def record_triage(results: list[TriageResult]) -> None:
        store.add_triage_results(run_id, results)
        metrics.add_triage(results)

    def record_scores(results: list[ScoreResult]) -> None:
        store.add_score_results(run_id, results)
        metrics.scored += len(results)

    failures = runner.run(
        "triage",
        with_similar_together(queue, found),
        triage,
        record_triage,
    )
    return failures + runner.run(
        "score",
        store.awaiting_score(),
        score,
        record_scores,
    )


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
