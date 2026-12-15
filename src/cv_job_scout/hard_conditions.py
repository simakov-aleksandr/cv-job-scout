"""Hard conditions: unambiguous rules of the candidate profile that drop a vacancy before any model sees it."""

from datetime import datetime, timedelta

from cv_job_scout.models import HardCondition, Vacancy
from cv_job_scout.profile import HardConditions


def failed_condition(
    vacancy: Vacancy, conditions: HardConditions, now: datetime
) -> HardCondition | None:
    """The first hard condition the vacancy breaks, or None if it goes on to triage."""
    max_age = conditions.max_age_days
    published = vacancy.published_at
    if max_age and published and now - published > timedelta(days=max_age):
        return "max_age_days"
    return None
