"""`rescore`: vacancies dropped lately get another chance under the current candidate profile."""

from datetime import timedelta
from typing import Any

import pytest

from cv_job_scout.cli import main
from cv_job_scout.lock import run_lock
from cv_job_scout.models import Vacancy, VacancyStatus
from cv_job_scout.store import open_store
from cv_job_scout.workspace import load_workspace
from tests.conftest import EU_PRODUCT, Scout
from tests.test_hard_conditions import compensation

FLOOR = '\nmin_salary = {}\ncurrency = "EUR"\nperiod = "month"\n'
UNWANTED_DOMAIN = """
[[rejection_reasons]]
id = "unwanted_domain"
description = "The employer or the product is in an unwanted domain."
"""


def rescore(scout: Scout, *options: str) -> int:
    return main(
        ["rescore", "--workspace", str(scout.folder), *options], now=scout.clock
    )


def edit_profile(scout: Scout, old: str, new: str) -> None:
    path = scout.folder / "profile.toml"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def set_hard_conditions(scout: Scout, conditions: str) -> None:
    """Replace the profile's hard conditions, which it ends with."""
    path = scout.folder / "profile.toml"
    head, _, _ = path.read_text(encoding="utf-8").partition("[hard_conditions]")
    path.write_text(f"{head}[hard_conditions]\n{conditions}", encoding="utf-8")


@pytest.fixture
def product(ashby_linear: dict[str, Any]) -> dict[str, Any]:
    """The only job left on Linear's board, its product engineer."""
    job = ashby_linear["jobs"][2]
    ashby_linear["jobs"] = [job]
    return job


def test_a_vacancy_below_the_old_salary_floor_is_scored_once_the_floor_is_lowered(
    scout: Scout, product: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    product["compensation"] = compensation("EUR", "1 MONTH", 2900, 2900)
    set_hard_conditions(scout, FLOOR.format(3000))
    scout.run()
    assert scout.statuses() == {EU_PRODUCT: "filtered"}
    set_hard_conditions(scout, FLOOR.format(2500))

    assert rescore(scout) == 0

    assert "1 dropped by a hard condition, 0 by triage" in capsys.readouterr().out
    vacancy = scout.vacancies()[EU_PRODUCT]
    assert (vacancy.status, vacancy.hard_condition) == ("carried_over", None)
    scout.run()
    assert scout.evaluator.keys("score") == [[EU_PRODUCT]]
    assert scout.statuses() == {EU_PRODUCT: "scored"}


def test_a_vacancy_is_triaged_again_once_its_rejection_reason_is_removed(
    scout: Scout, product: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    scout.evaluator.rejected = {EU_PRODUCT: "unwanted_domain"}
    scout.run()
    assert scout.statuses() == {EU_PRODUCT: "triaged_out"}
    edit_profile(scout, UNWANTED_DOMAIN, "")
    scout.evaluator.rejected = {}

    assert rescore(scout) == 0

    assert "0 dropped by a hard condition, 1 by triage" in capsys.readouterr().out
    assert scout.statuses() == {EU_PRODUCT: "carried_over"}
    scout.run()
    assert scout.evaluator.keys("triage") == [[EU_PRODUCT], [EU_PRODUCT]]
    assert scout.statuses() == {EU_PRODUCT: "scored"}


def test_a_filtered_vacancy_that_still_breaks_a_hard_condition_stays_with_its_new_reason(
    scout: Scout, product: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    product["compensation"] = compensation("EUR", "1 MONTH", 2900, 2900)
    set_hard_conditions(scout, FLOOR.format(3000))
    scout.run()
    set_hard_conditions(scout, 'title_stop_words = ["Product"]\n')

    assert rescore(scout) == 0

    assert "0 dropped by a hard condition, 0 by triage" in capsys.readouterr().out
    vacancy = scout.vacancies()[EU_PRODUCT]
    assert (vacancy.status, vacancy.hard_condition) == ("filtered", "title_stop_words")


@pytest.mark.parametrize(
    "status",
    ["new", "baseline", "duplicate", "triaged", "scored", "notified", "closed"],
)
def test_a_vacancy_that_was_not_dropped_is_not_moved(
    scout: Scout, status: VacancyStatus
) -> None:
    vacancy = Vacancy(
        key="ashby:linear:1",
        source="ashby:linear",
        url="https://jobs.ashbyhq.com/linear/1",
        company="Linear",
        title="Senior Engineer",
        text="We build tools for developers.",
        status=status,
    )
    with open_store(load_workspace(scout.folder).db_path) as store:
        now = scout.clock.current
        store.add_poll(store.open_run(now), vacancy.source, [vacancy], now)

    assert rescore(scout) == 0

    assert scout.statuses() == {vacancy.key: status}


@pytest.mark.parametrize(
    ("options", "age", "status"),
    [
        ([], timedelta(days=7), "carried_over"),
        ([], timedelta(days=7, minutes=1), "triaged_out"),
        (["--days", "2"], timedelta(days=2), "carried_over"),
        (["--days", "2"], timedelta(days=2, minutes=1), "triaged_out"),
    ],
)
def test_a_vacancy_first_found_before_the_last_days_is_not_moved(
    scout: Scout,
    product: dict[str, Any],
    options: list[str],
    age: timedelta,
    status: str,
) -> None:
    scout.evaluator.rejected = {EU_PRODUCT: "unwanted_domain"}
    scout.run()
    scout.clock.current += age

    assert rescore(scout, *options) == 0

    assert scout.statuses() == {EU_PRODUCT: status}


def test_a_filtered_vacancy_first_found_before_the_last_days_is_not_moved(
    scout: Scout, product: dict[str, Any]
) -> None:
    product["compensation"] = compensation("EUR", "1 MONTH", 2900, 2900)
    set_hard_conditions(scout, FLOOR.format(3000))
    scout.run()
    set_hard_conditions(scout, "")
    scout.clock.current += timedelta(days=7, minutes=1)

    assert rescore(scout) == 0

    assert scout.statuses() == {EU_PRODUCT: "filtered"}


def test_rescore_while_a_run_is_going_changes_nothing(
    scout: Scout, product: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    scout.evaluator.rejected = {EU_PRODUCT: "unwanted_domain"}
    scout.run()

    with run_lock(load_workspace(scout.folder).lock_path):
        assert rescore(scout) == 2

    assert "another run is going" in capsys.readouterr().err
    assert scout.statuses() == {EU_PRODUCT: "triaged_out"}


@pytest.mark.parametrize("days", ["0", "-1", "week", "999999999999"])
def test_rescore_refuses_a_senseless_number_of_days(
    scout: Scout, days: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit, match="2"):
        rescore(scout, f"--days={days}")

    assert "--days: must be" in capsys.readouterr().err


def test_rescore_outside_a_workspace_creates_nothing(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    (scout.folder / "cv-job-scout.toml").unlink()

    assert rescore(scout) == 2

    assert "is not a workspace" in capsys.readouterr().err
    assert not (scout.folder / "data").exists()
