"""Rescore: after the candidate profile changed, vacancies dropped lately get another chance."""

from datetime import datetime

from cv_job_scout.hard_conditions import failed_condition
from cv_job_scout.lock import run_lock
from cv_job_scout.models import VacancyStatus
from cv_job_scout.store import open_store
from cv_job_scout.workspace import Workspace


def rescore(
    workspace: Workspace, since: datetime, now: datetime
) -> dict[VacancyStatus, int]:
    """Carry the vacancies first found since then and dropped over to the next run.

    Those a hard condition dropped go only if they pass the current ones. The others get the condition they break now.
    Returns how many vacancies moved, by the status they had.

    Raises RunInProgressError, with nothing done, when a run is going in the workspace.
    """
    with run_lock(workspace.lock_path), open_store(workspace.db_path) as store:
        passed: list[str] = []
        for vacancy in store.found_since("filtered", since):
            if condition := failed_condition(vacancy, workspace.profile, now):
                store.set_filtered(vacancy.key, condition)
            else:
                passed.append(vacancy.key)
        triaged_out = [
            vacancy.key for vacancy in store.found_since("triaged_out", since)
        ]
        store.carry_over([*passed, *triaged_out])
    return {"filtered": len(passed), "triaged_out": len(triaged_out)}
