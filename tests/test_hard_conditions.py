"""Hard conditions of the candidate profile, applied by `run` before any model sees a vacancy."""

from typing import Any

import pytest

from tests.conftest import LINEAR_BOARD, Scout

SALARY_FLOOR = """
min_salary = 3000
currency = "EUR"
period = "month"
currency_margin = 0.1

[currency_rates]
USD = 0.9
"""


def outcome(scout: Scout, conditions: str, **job: object) -> str | None:
    """Run on a board with one vacancy: the hard condition that dropped it, or None if it went to triage."""
    profile = scout.folder / "profile.toml"
    with profile.open("a", encoding="utf-8") as file:
        # The profile ends with its [hard_conditions].
        file.write(conditions)
    board: dict[str, Any] = scout.boards.answers[LINEAR_BOARD]
    board["jobs"] = [board["jobs"][0] | job]

    assert scout.run().failures == []

    [vacancy] = scout.vacancies().values()
    triaged = [key for batch in scout.evaluator.keys("triage") for key in batch]
    assert triaged == ([] if vacancy.hard_condition else [vacancy.key])
    assert (vacancy.status == "filtered") == bool(vacancy.hard_condition)
    return vacancy.hard_condition


def compensation(
    currency: str, interval: str, low: float | None, high: float | None
) -> dict[str, Any]:
    salary = {
        "compensationType": "Salary",
        "interval": interval,
        "currencyCode": currency,
        "minValue": low,
        "maxValue": high,
    }
    return {"summaryComponents": [salary]}


@pytest.mark.parametrize(
    ("salary", "dropped"),
    [
        (("EUR", "1 MONTH", 2900, 2900), True),
        (("EUR", "1 MONTH", 3000, 3000), False),
        # The top of the range counts.
        (("EUR", "1 MONTH", 2000, 3000), False),
        (("EUR", "1 MONTH", None, 2900), True),
        # "From 2900" does not say how high it goes.
        (("EUR", "1 MONTH", 2900, None), False),
        (("EUR", "1 YEAR", 30_000, 35_000), True),
        (("EUR", "1 YEAR", 30_000, 36_000), False),
        # 2550 EUR a month, 2805 with the margin.
        (("USD", "1 YEAR", 34_000, 34_000), True),
        # 2850 EUR a month, 3135 with the margin.
        (("USD", "1 YEAR", 38_000, 38_000), False),
        (("usd", "1 MONTH", 100, 100), True),
        # No rate for the currency.
        (("JPY", "1 MONTH", 1, 1), False),
    ],
)
def test_a_salary_below_the_floor_drops_a_vacancy(
    scout: Scout, salary: tuple[str, str, float | None, float | None], dropped: bool
) -> None:
    result = outcome(scout, SALARY_FLOOR, compensation=compensation(*salary))

    assert result == ("min_salary" if dropped else None)


def test_a_vacancy_without_a_salary_is_not_dropped_for_it(scout: Scout) -> None:
    assert outcome(scout, SALARY_FLOOR) is None


@pytest.mark.parametrize(("amount", "dropped"), [(2999, True), (3000, False)])
def test_a_yearly_floor_is_compared_by_month(
    scout: Scout, amount: int, dropped: bool
) -> None:
    floor = '\nmin_salary = 36000\ncurrency = "eur"\nperiod = "year"\n'
    stated = compensation("EUR", "1 MONTH", amount, amount)

    result = outcome(scout, floor, compensation=stated)

    assert result == ("min_salary" if dropped else None)


TITLE_STOP_WORDS = '\ntitle_stop_words = ["Lead", "Forward  Deployed", "Intern"]\n'


@pytest.mark.parametrize(
    ("title", "dropped"),
    [
        ("Forward Deployed Engineer, EMEA", True),
        ("Senior FORWARD DEPLOYED Engineer", True),
        ("Forward-Deployed Engineer", True),
        ("Senior/Lead Frontend Engineer", True),
        ("Engineer (Lead)", True),
        ("Forward-looking Engineer, deployed systems", False),
        ("Leading Engineer", False),
        ("Senior Engineer, Internal Tools", False),
    ],
)
def test_a_stop_word_or_phrase_in_the_title_drops_a_vacancy(
    scout: Scout, title: str, dropped: bool
) -> None:
    result = outcome(scout, TITLE_STOP_WORDS, title=title)

    assert result == ("title_stop_words" if dropped else None)


STACK = """
title_stop_stack = ["Java", "C++", "C#", ".NET", "Go Developer"]
title_wanted_stack = ["React", "Python", "Fullstack"]
"""


@pytest.mark.parametrize(
    ("title", "dropped"),
    [
        ("Senior Java Developer", True),
        ("C++ Engineer", True),
        ("Senior C# Developer", True),
        ("Backend Engineer (.NET)", True),
        ("Senior Go Developer", True),
        ("Senior Java/Python Engineer", False),
        ("Fullstack Engineer (Java + React)", False),
        ("Senior JavaScript Engineer", False),
        ("Go-To-Market Engineer", False),
        ("Senior Engineer", False),
    ],
)
def test_a_stop_stack_in_the_title_drops_a_vacancy_unless_a_wanted_one_is_there_too(
    scout: Scout, title: str, dropped: bool
) -> None:
    result = outcome(scout, STACK, title=title)

    assert result == ("title_stop_stack" if dropped else None)


@pytest.mark.parametrize(
    ("company", "dropped"),
    [("Acme Recruitment", True), ("Recruitmentee", False), ("Linear", False)],
)
def test_a_stop_word_in_the_company_name_drops_a_vacancy(
    scout: Scout, company: str, dropped: bool
) -> None:
    sources = scout.folder / "sources.toml"
    text = sources.read_text(encoding="utf-8").replace('"Linear"', f'"{company}"')
    sources.write_text(text, encoding="utf-8")

    result = outcome(scout, '\ncompany_stop_words = ["recruitment"]\n')

    assert result == ("company_stop_words" if dropped else None)


@pytest.mark.parametrize(
    ("accepted", "job", "dropped"),
    [
        (["remote"], {"workplaceType": "Hybrid", "location": "Berlin"}, True),
        (["remote"], {"workplaceType": "OnSite", "location": "Berlin"}, True),
        (["remote"], {"location": "London (On-site)"}, True),
        (["remote"], {"location": "Warsaw, hybrid"}, True),
        (["remote", "hybrid"], {"workplaceType": "OnSite"}, True),
        (["remote", "hybrid"], {"workplaceType": "Hybrid"}, False),
        (["hybrid", "onsite"], {"workplaceType": "Remote"}, True),
        # It contradicts itself, so triage reads it.
        (
            ["remote"],
            {"location": "Hybrid", "descriptionPlain": "The role is fully remote."},
            False,
        ),
        (
            ["remote"],
            {"workplaceType": "Hybrid", "descriptionPlain": "You can work remotely."},
            False,
        ),
        (["remote"], {"workplaceType": "Hybrid", "title": "Engineer (Remote)"}, False),
        (["remote"], {"workplaceType": "Hybrid", "location": "Remote, EU"}, False),
        (["remote"], {"workplaceType": "Hybrid", "isRemote": True}, False),
        # No type is stated, and an office in the text is not where the role is.
        (["remote"], {"location": "Berlin"}, False),
        (["remote"], {"descriptionPlain": "Our office is hybrid."}, False),
        ([], {"workplaceType": "OnSite"}, False),
    ],
)
def test_a_workplace_type_the_candidate_does_not_accept_drops_a_vacancy(
    scout: Scout, accepted: list[str], job: dict[str, object], dropped: bool
) -> None:
    unstated: dict[str, object] = {
        "workplaceType": None,
        "isRemote": None,
        "location": None,
        "descriptionPlain": "We build tools for developers.",
    }

    result = outcome(scout, f"\nworkplace_types = {accepted}\n", **unstated | job)

    assert result == ("workplace_types" if dropped else None)
