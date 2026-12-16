"""Runs a stage's model calls several at a time, with one more try for a batch that got no valid answer."""

import threading
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from itertools import batched

from cv_job_scout.evaluator import EvaluationError, Stage, SubscriptionLimitError
from cv_job_scout.models import Vacancy

# The model call of one batch, under the name its files get.
type BatchCall[Result] = Callable[[str], list[Result]]


class BatchRunner:
    """The model calls of one run. A spent subscription stops them all, in every stage."""

    def __init__(self, size: int, concurrency: int) -> None:
        self._size = size
        self._concurrency = concurrency
        # No call starts once it is set.
        self._stopped = threading.Event()
        # Why the subscription gives no more answers.
        self.limit_reason: str | None = None

    def run[Result](
        self,
        stage: Stage,
        vacancies: Sequence[Vacancy],
        prepare: Callable[[Sequence[Vacancy]], BatchCall[Result]],
        record: Callable[[list[Result]], None],
    ) -> list[str]:
        """Returns the failed batches, each with the reason.

        Only the calls run in other threads. `prepare` and `record` run in this one, so they may use the store:
        `prepare` just before the batch's call starts, `record` as soon as it returns.
        """
        failures: dict[int, str] = {}
        batches = enumerate(batched(vacancies, self._size, strict=False), start=1)
        running: dict[Future[list[Result]], int] = {}
        pool = ThreadPoolExecutor(self._concurrency)
        try:
            while True:
                while len(running) < self._concurrency and not self._stopped.is_set():
                    if (following := next(batches, None)) is None:
                        break
                    number, batch = following
                    call = prepare(batch)
                    name = f"{stage}-{number:02}"
                    running[pool.submit(self._with_retry, call, name)] = number
                if not running:
                    break
                for finished in wait(running, return_when=FIRST_COMPLETED).done:
                    number = running.pop(finished)
                    try:
                        record(finished.result())
                    except SubscriptionLimitError as error:
                        self.limit_reason = str(error)
                    except EvaluationError as error:
                        failures[number] = f"{stage} batch {number}: {error}"
        finally:
            # Already so, unless this is an error on its way out: then no call may be tried again.
            if running:
                self._stopped.set()
            pool.shutdown()
        return [failures[number] for number in sorted(failures)]

    def _with_retry[Result](self, call: BatchCall[Result], name: str) -> list[Result]:
        try:
            return self._try(call, name)
        except EvaluationError:
            if self._stopped.is_set():
                raise
            return self._try(call, f"{name}-retry")

    def _try[Result](self, call: BatchCall[Result], name: str) -> list[Result]:
        try:
            return call(name)
        except SubscriptionLimitError:
            self._stopped.set()
            raise
