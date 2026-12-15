"""Fields that several sources' answers give the same way."""

from collections.abc import Iterable

from cv_job_scout.models import Salary, SalaryPeriod


def place_name(*parts: str | None) -> str | None:
    """ "City, Region, Country" of a place's parts, without the empty and repeated ones."""
    return ", ".join(dict.fromkeys(part for part in parts if part)) or None


def place_names(names: Iterable[str | None]) -> str | None:
    """All the places of a vacancy in one location, each once."""
    return "; ".join(dict.fromkeys(name for name in names if name)) or None


def remote_among(places_say_remote: list[bool]) -> tuple[bool | None, str | None]:
    """`is_remote` and `workplace_type` of a vacancy on a board that tells of remote work only by a place's name.

    Any other place says nothing of it, unless a remote one is beside it: then the candidate chooses.
    """
    if not any(places_say_remote):
        return None, None
    return True, "remote" if all(places_say_remote) else "remote, onsite"


def required_description(text: str, vacancy_id: str) -> str:
    """The text, or a ValueError if it is empty: nothing can be judged by a vacancy that should have one and does not."""
    if not text:
        raise ValueError(f"vacancy {vacancy_id} without a description")
    return text


def stated_salary(
    low: float | str | None,
    high: float | str | None,
    currency: str | None,
    period: SalaryPeriod | None,
) -> Salary | None:
    """The stated range, if it is monthly or yearly: a salary floor has no other periods.

    Sources give a bound that was not filled in as null, an empty string or 0.
    """
    bottom, top = float(low or 0) or None, float(high or 0) or None
    if not currency or not period or not (bottom or top):
        return None
    return Salary(min=bottom, max=top, currency=currency, period=period)
