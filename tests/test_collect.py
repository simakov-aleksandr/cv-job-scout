from datetime import UTC, datetime, timedelta
from typing import Any

from cv_job_scout.models import Salary
from tests.conftest import EU_FULLSTACK, EU_PRODUCT, NA_FULLSTACK, Scout


def test_listed_ashby_jobs_become_new_vacancies(scout: Scout) -> None:
    scout.evaluator.failing = {"triage"}

    scout.run()

    assert scout.statuses() == {
        EU_FULLSTACK: "new",
        NA_FULLSTACK: "new",
        EU_PRODUCT: "new",
    }
    vacancy = scout.vacancies()[EU_FULLSTACK]
    assert vacancy.source == "ashby:linear"
    assert vacancy.company == "Linear"
    assert vacancy.title == "Senior Fullstack Engineer"
    assert (
        vacancy.url
        == "https://jobs.ashbyhq.com/linear/d3bc1ced-3ce4-4086-a050-555055dbb1ff"
    )
    assert vacancy.location == "Europe"
    assert vacancy.is_remote is True
    assert vacancy.workplace_type == "Remote"
    assert vacancy.published_at == datetime(2026, 10, 5, 20, 13, 45, 158000, tzinfo=UTC)
    assert vacancy.text.startswith("At Linear, we're building")


def test_a_vacancy_older_than_max_age_days_is_filtered(scout: Scout) -> None:
    scout.evaluator.failing = {"triage"}
    # Seven days after the first vacancy was published and a minute more.
    scout.clock.current = datetime(2026, 10, 12, 20, 15, tzinfo=UTC)

    scout.run()

    assert scout.statuses() == {
        EU_FULLSTACK: "filtered",
        NA_FULLSTACK: "new",
        EU_PRODUCT: "new",
    }
    assert scout.vacancies()[EU_FULLSTACK].hard_condition == "max_age_days"


def test_a_vacancy_left_in_the_queue_is_checked_again_in_the_next_run(
    scout: Scout,
) -> None:
    scout.evaluator.failing = {"triage"}
    scout.run()

    scout.clock.current = datetime(2026, 10, 12, 20, 15, tzinfo=UTC)
    scout.boards.answers["linear"] = {"jobs": []}
    scout.run()

    assert scout.statuses()[EU_FULLSTACK] == "filtered"


def test_a_vacancy_that_waited_for_scoring_too_long_is_filtered(scout: Scout) -> None:
    scout.evaluator.failing = {"score"}
    scout.run()

    scout.evaluator.failing = set()
    scout.clock.current = datetime(2026, 10, 12, 20, 15, tzinfo=UTC)
    scout.run()

    assert scout.statuses() == {
        EU_FULLSTACK: "filtered",
        NA_FULLSTACK: "scored",
        EU_PRODUCT: "scored",
    }


def test_max_age_days_may_be_longer_than_history(scout: Scout) -> None:
    candidate_profile = scout.folder / "profile.toml"
    text = candidate_profile.read_text(encoding="utf-8")
    text = text.replace("max_age_days = 7", "max_age_days = 999999")
    candidate_profile.write_text(text, encoding="utf-8")

    scout.run()

    assert "filtered" not in scout.statuses().values()


def test_undated_vacancies_of_a_first_poll_are_the_baseline(
    scout: Scout, ashby_linear: dict[str, Any]
) -> None:
    dated, undated, late = ashby_linear["jobs"][:3]
    undated["publishedAt"] = late["publishedAt"] = None
    ashby_linear["jobs"] = [dated, undated]
    scout.run()

    ashby_linear["jobs"] = [dated, undated, late]
    scout.clock.current += timedelta(hours=9)
    scout.run()

    # Only the vacancy that appeared after the first poll is known to be new.
    assert scout.evaluator.keys("triage") == [[EU_FULLSTACK], [EU_PRODUCT]]
    assert scout.statuses()[NA_FULLSTACK] == "baseline"


def test_a_failed_poll_is_not_a_first_poll(
    scout: Scout, ashby_linear: dict[str, Any]
) -> None:
    ashby_linear["jobs"][0]["publishedAt"] = None
    scout.boards.answers["linear"] = 503
    assert scout.run().failures == ["ashby:linear: HTTP 503"]

    scout.boards.answers["linear"] = ashby_linear
    scout.run()

    assert scout.statuses()[EU_FULLSTACK] == "baseline"


def test_a_failed_board_does_not_stop_the_others(scout: Scout) -> None:
    sources = scout.folder / "sources.toml"
    broken = '[[board]]\nadapter = "ashby"\nslug = "acme"\ncompany = "Acme"\n'
    sources.write_text(broken + sources.read_text(encoding="utf-8"), encoding="utf-8")
    scout.boards.answers["acme"] = {"unexpected": True}

    result = scout.run()

    assert len(scout.vacancies()) == 3
    assert result.failures == ["ashby:acme: unexpected answer: KeyError: 'jobs'"]


def test_a_monthly_or_yearly_salary_and_an_html_description_are_read(
    scout: Scout, ashby_linear: dict[str, Any]
) -> None:
    yearly, hourly = ashby_linear["jobs"][:2]
    amount = {
        "compensationType": "Salary",
        "currencyCode": "EUR",
        "minValue": 90000,
        "maxValue": 120000,
    }
    yearly["compensation"]["summaryComponents"] = [
        {"compensationType": "EquityPercentage", "interval": "NONE"},
        amount | {"interval": "1 YEAR"},
    ]
    hourly["compensation"]["summaryComponents"] = [amount | {"interval": "1 HOUR"}]
    del yearly["descriptionPlain"]
    yearly["descriptionHtml"] = (
        "<p>Build&nbsp;things</p><ul><li>React</li></ul><style>p {}</style>"
    )

    scout.run()

    vacancies = scout.vacancies()
    stated = vacancies[EU_FULLSTACK]
    assert stated.salary == Salary(min=90000, max=120000, currency="EUR", period="year")
    assert stated.text == "Build things\n- React"
    assert vacancies[NA_FULLSTACK].salary is None
