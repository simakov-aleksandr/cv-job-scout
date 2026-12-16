"""Hard conditions: unambiguous rules of the candidate profile that drop a vacancy before any model sees it."""

import re
from collections.abc import Sequence
from datetime import datetime, timedelta

from cv_job_scout.models import (
    HardCondition,
    Salary,
    SalaryPeriod,
    Vacancy,
    WorkplaceType,
)
from cv_job_scout.profile import CandidateProfile, HardConditions

# How vacancies name each workplace type.
WORKPLACE_NAMES: dict[WorkplaceType, re.Pattern[str]] = {
    "remote": re.compile(
        r"\b(remote(ly)?|worldwide|work from (home|anywhere))\b", re.IGNORECASE
    ),
    "hybrid": re.compile(r"\bhybrid\b", re.IGNORECASE),
    "onsite": re.compile(r"\b(on[\W_]?site|in[\W_]?office)\b", re.IGNORECASE),
}


def failed_condition(
    vacancy: Vacancy, profile: CandidateProfile, now: datetime
) -> HardCondition | None:
    """The first hard condition the vacancy breaks, or None if it goes on to triage."""
    conditions = profile.hard_conditions
    if is_too_old(vacancy.published_at, conditions, now):
        return "max_age_days"
    if vacancy.salary and is_below_floor(vacancy.salary, profile):
        return "min_salary"
    # One role that fits is enough to keep a vacancy that offers several.
    failed = [
        failed_title_condition(role, conditions)
        for role in vacancy.roles or (vacancy.title,)
    ]
    if all(failed):
        return failed[0]
    if names_any(vacancy.company, conditions.company_stop_words):
        return "company_stop_words"
    if has_unaccepted_workplace(vacancy, conditions.workplace_types):
        return "workplace_types"
    return None


def is_too_old(
    published: datetime | None, conditions: HardConditions, now: datetime
) -> bool:
    max_age = conditions.max_age_days
    return bool(max_age and published and now - published > timedelta(days=max_age))


def failed_title_condition(
    title: str, conditions: HardConditions
) -> HardCondition | None:
    if names_any(title, conditions.title_stop_words):
        return "title_stop_words"
    if names_any(title, conditions.title_stop_stack) and not names_any(
        title, conditions.title_wanted_stack
    ):
        return "title_stop_stack"
    return None


def names_any(text: str, phrases: Sequence[str]) -> bool:
    """Whether the text has any of the phrases as whole words, in any case: Java is not JavaScript, C is not C++.

    A space in a phrase matches a hyphen too.
    """
    return any(
        re.search(
            rf"(?<![\w+#.]){r'[\s-]+'.join(map(re.escape, phrase.split()))}(?![\w+#])",
            text,
            re.IGNORECASE,
        )
        for phrase in phrases
    )


def is_below_floor(salary: Salary, profile: CandidateProfile) -> bool:
    """Whether even the top of the range is below the salary floor. False when there is no telling: the range has
    no top, or its currency has no rate.
    """
    conditions = profile.hard_conditions
    if conditions.min_salary is None or conditions.period is None or salary.max is None:
        return False
    top = per_month(salary.max, salary.period)
    currency = salary.currency.upper()
    if currency != conditions.currency:
        rate = profile.currency_rates.get(currency)
        if rate is None:
            return False
        top *= rate * (1 + conditions.currency_margin)
    return top < per_month(conditions.min_salary, conditions.period)


def per_month(amount: float, period: SalaryPeriod) -> float:
    return amount / 12 if period == "year" else amount


def has_unaccepted_workplace(
    vacancy: Vacancy, accepted: Sequence[WorkplaceType]
) -> bool:
    """Whether the workplace type or the location names a type the candidate does not accept, and nothing in the
    vacancy names an accepted one. A vacancy that contradicts itself is left to triage, which reads the text.
    """
    if not accepted:
        return False
    stated = f"{vacancy.workplace_type or ''}\n{vacancy.location or ''}"
    if not workplaces_named(stated) - set(accepted):
        return False
    named = workplaces_named(f"{stated}\n{vacancy.title}\n{vacancy.text}")
    if vacancy.is_remote:
        named.add("remote")
    return named.isdisjoint(accepted)


def workplaces_named(text: str) -> set[WorkplaceType]:
    return {name for name, pattern in WORKPLACE_NAMES.items() if pattern.search(text)}
