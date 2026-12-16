"""Duplicates and seen vacancies, through `run`: Linear's board and a mirror that lists the same roles."""

import copy
from datetime import timedelta
from typing import Any

import pytest

from cv_job_scout.evaluator import ModelCall
from tests.conftest import (
    EU_FULLSTACK,
    EU_PRODUCT,
    LINEAR_BOARD,
    NA_FULLSTACK,
    Scout,
)

MIRROR = '[[board]]\nadapter = "ashby"\nslug = "mirror"\ncompany = "Linear, Inc."\n'
MIRROR_BOARD = LINEAR_BOARD.replace("linear", "mirror")
MIRRORED_FULLSTACK = EU_FULLSTACK.replace("linear", "mirror")
MIRRORED_PRODUCT = EU_PRODUCT.replace("linear", "mirror")


@pytest.fixture
def product(ashby_linear: dict[str, Any]) -> dict[str, Any]:
    """The only job left on Linear's board, its product engineer."""
    job = ashby_linear["jobs"][2]
    ashby_linear["jobs"] = [job]
    return job


def add_mirror(scout: Scout, *jobs: dict[str, Any]) -> None:
    """Adds the mirror after Linear's board, listing the same jobs."""
    with (scout.folder / "sources.toml").open("a", encoding="utf-8") as file:
        file.write(MIRROR)
    scout.boards.answers[MIRROR_BOARD] = {"jobs": copy.deepcopy(list(jobs))}


def offered_keys(scout: Scout) -> dict[str, list[str]]:
    return {
        key: [possible["key"] for possible in offered]
        for key, offered in scout.evaluator.offered().items()
    }


def test_the_second_listing_of_a_role_in_one_run_is_dropped_as_a_duplicate(
    scout: Scout, product: dict[str, Any]
) -> None:
    add_mirror(scout, product)
    scout.evaluator.decisions = {MIRRORED_PRODUCT: "duplicate"}

    assert scout.run().failures == []

    assert offered_keys(scout) == {EU_PRODUCT: [], MIRRORED_PRODUCT: [EU_PRODUCT]}
    assert scout.evaluator.keys("score") == [[EU_PRODUCT]]
    assert scout.statuses() == {EU_PRODUCT: "scored", MIRRORED_PRODUCT: "duplicate"}


def test_a_vacancy_in_a_later_batch_is_offered_the_earlier_one(
    scout: Scout, product: dict[str, Any]
) -> None:
    (scout.folder / "cv-job-scout.toml").write_text(
        "batch_size = 1\nconcurrency = 1\n", encoding="utf-8"
    )
    add_mirror(scout, product)

    scout.run()

    assert offered_keys(scout) == {EU_PRODUCT: [], MIRRORED_PRODUCT: [EU_PRODUCT]}


def test_a_duplicate_of_a_vacancy_from_an_earlier_digest_is_not_shown(
    scout: Scout, product: dict[str, Any]
) -> None:
    scout.evaluator.scores = {EU_PRODUCT: 90, MIRRORED_PRODUCT: 90}
    scout.run()
    assert scout.statuses() == {EU_PRODUCT: "notified"}
    scout.evaluator.calls.clear()
    add_mirror(scout, product)
    scout.evaluator.decisions = {MIRRORED_PRODUCT: "duplicate"}

    digest = scout.run().digest_file.read_text(encoding="utf-8")

    [offered] = scout.evaluator.offered()[MIRRORED_PRODUCT]
    assert offered == {
        "key": EU_PRODUCT,
        "source": "ashby:linear",
        "company": "Linear",
        "title": "Senior Product Engineer",
        "url": "https://jobs.ashbyhq.com/linear/069c4628-88d7-4e4d-b393-c996fc7f3076",
        "location": "Europe",
        "summary": f"Summary of {EU_PRODUCT}",
        "text": None,
    }
    assert scout.evaluator.keys("score") == []
    assert scout.statuses()[MIRRORED_PRODUCT] == "duplicate"
    assert digest == "No new matches (1 reviewed)\n"


def test_a_possible_duplicate_of_the_same_batch_is_offered_without_its_text(
    scout: Scout, product: dict[str, Any]
) -> None:
    add_mirror(scout, product)

    scout.run()

    [offered] = scout.evaluator.offered()[MIRRORED_PRODUCT]
    # The message has the whole vacancy already.
    assert (offered["summary"], offered["text"]) == (None, None)


def test_a_possible_duplicate_of_an_earlier_batch_is_offered_with_its_summary(
    scout: Scout, product: dict[str, Any]
) -> None:
    (scout.folder / "cv-job-scout.toml").write_text(
        "batch_size = 1\nconcurrency = 1\n", encoding="utf-8"
    )
    add_mirror(scout, product)

    scout.run()

    [offered] = scout.evaluator.offered()[MIRRORED_PRODUCT]
    assert offered["summary"] == f"Summary of {EU_PRODUCT}"
    assert offered["text"] is None


def test_a_possible_duplicate_whose_batch_failed_is_offered_with_its_whole_text(
    scout: Scout, product: dict[str, Any]
) -> None:
    (scout.folder / "cv-job-scout.toml").write_text(
        "batch_size = 1\nconcurrency = 1\n", encoding="utf-8"
    )
    # The start of the text may be the same in every vacancy of the company.
    product["descriptionPlain"] = "About us. " * 1000 + "The Payments team."
    add_mirror(scout, product)

    def without_first(call: ModelCall, answer: dict[str, Any]) -> object:
        is_first = [r["key"] for r in answer["results"]] == [EU_PRODUCT]
        return {"results": []} if is_first else answer

    scout.evaluator.distort = without_first

    scout.run()

    [offered] = scout.evaluator.offered()[MIRRORED_PRODUCT]
    assert offered["summary"] is None
    assert offered["text"].endswith("The Payments team.")


def test_an_outdated_summary_does_not_describe_a_vacancy_that_is_new_again(
    scout: Scout, product: dict[str, Any]
) -> None:
    scout.evaluator.rejected = {EU_PRODUCT: "other"}
    scout.run()
    product |= salary(90000)
    add_mirror(scout, product)

    scout.run()

    [offered] = scout.evaluator.offered()[MIRRORED_PRODUCT]
    assert offered["summary"] is None


def test_a_duplicate_that_triage_rejects_as_well_is_a_duplicate(
    scout: Scout, product: dict[str, Any]
) -> None:
    add_mirror(scout, product)
    scout.evaluator.rejected = {EU_PRODUCT: "other", MIRRORED_PRODUCT: "other"}
    scout.evaluator.decisions = {MIRRORED_PRODUCT: "duplicate"}

    scout.run()

    assert scout.statuses() == {
        EU_PRODUCT: "triaged_out",
        MIRRORED_PRODUCT: "duplicate",
    }


@pytest.mark.parametrize("decision", ["different", "unclear"])
def test_the_same_title_in_another_team_is_scored_unless_it_is_surely_a_duplicate(
    scout: Scout, decision: str
) -> None:
    scout.evaluator.decisions = {NA_FULLSTACK: decision}

    scout.run()

    assert offered_keys(scout) == {
        EU_FULLSTACK: [],
        NA_FULLSTACK: [EU_FULLSTACK],
        EU_PRODUCT: [],
    }
    assert scout.evaluator.keys("score") == [[EU_FULLSTACK, NA_FULLSTACK, EU_PRODUCT]]


def test_a_vacancy_republished_after_an_earlier_one_was_too_old_is_evaluated_on_its_own(
    scout: Scout, product: dict[str, Any]
) -> None:
    fresh = copy.deepcopy(product)
    product["publishedAt"] = "2026-09-01T00:00:00.000+00:00"
    scout.run()
    assert scout.statuses() == {EU_PRODUCT: "filtered"}
    add_mirror(scout, fresh)

    scout.run()

    assert offered_keys(scout) == {MIRRORED_PRODUCT: []}
    assert scout.statuses()[MIRRORED_PRODUCT] == "scored"


def test_a_baseline_vacancy_is_not_a_possible_duplicate(
    scout: Scout, product: dict[str, Any]
) -> None:
    fresh = copy.deepcopy(product)
    product["publishedAt"] = None
    add_mirror(scout, fresh)

    scout.run()

    assert scout.statuses()[EU_PRODUCT] == "baseline"
    assert offered_keys(scout) == {MIRRORED_PRODUCT: []}


@pytest.mark.parametrize(
    ("title", "is_similar"),
    [
        ("Product Engineer", True),
        ("Sr. Product-Engineer, Payments", True),
        ("Senior Products Engineer", True),
        ("Senior Data Engineer", False),
        ("Senior", False),
    ],
)
def test_a_possible_duplicate_has_a_similar_title(
    scout: Scout, product: dict[str, Any], title: str, is_similar: bool
) -> None:
    add_mirror(scout, product | {"title": title})

    scout.run()

    assert offered_keys(scout)[MIRRORED_PRODUCT] == ([EU_PRODUCT] if is_similar else [])


def test_the_same_title_at_another_company_is_not_a_possible_duplicate(
    scout: Scout, product: dict[str, Any]
) -> None:
    add_mirror(scout, product)
    sources = scout.folder / "sources.toml"
    text = sources.read_text(encoding="utf-8")
    sources.write_text(text.replace("Linear, Inc.", "Acme"), encoding="utf-8")

    scout.run()

    assert offered_keys(scout)[MIRRORED_PRODUCT] == []


@pytest.mark.parametrize(
    ("answered", "failure"),
    [
        ([EU_PRODUCT, EU_PRODUCT], f"answered more than once: {EU_PRODUCT}"),
        ([EU_FULLSTACK], f"not a possible duplicate of {MIRRORED_PRODUCT}"),
        ([MIRRORED_PRODUCT], f"not a possible duplicate of {MIRRORED_PRODUCT}"),
    ],
    ids=["twice", "not offered", "itself"],
)
def test_an_answer_about_a_wrong_possible_duplicate_fails_the_batch(
    scout: Scout, product: dict[str, Any], answered: list[str], failure: str
) -> None:
    add_mirror(scout, product)

    def changed(call: ModelCall, answer: dict[str, Any]) -> object:
        if call.stage == "triage":
            answer["results"][1]["duplicates"] = [
                {"key": key, "decision": "duplicate"} for key in answered
            ]
        return answer

    scout.evaluator.distort = changed

    [reason] = scout.run().failures

    assert failure in reason
    assert set(scout.statuses().values()) == {"new"}


def salary(top: int) -> dict[str, Any]:
    """The compensation of a job that pays up to `top` euros a year."""
    component = {
        "compensationType": "Salary",
        "interval": "1 YEAR",
        "currencyCode": "EUR",
        "minValue": 60000,
        "maxValue": top,
    }
    return {"compensation": {"summaryComponents": [component]}}


LATER = {"publishedAt": "2026-10-08T12:00:00.000+00:00"}
EARLIER = {"publishedAt": "2026-10-04T12:00:00.000+00:00"}


@pytest.mark.parametrize(
    ("change", "is_changed"),
    [
        (salary(90000), True),
        ({"title": "Staff Product Engineer"}, True),
        ({"location": "Portugal"}, True),
        ({"isRemote": False}, True),
        ({"workplaceType": "Hybrid"}, True),
        (LATER, True),
        ({}, False),
        (EARLIER, False),
        ({"publishedAt": None}, False),
        ({"descriptionPlain": "Reworded."}, False),
    ],
)
def test_a_triaged_out_vacancy_is_triaged_again_once_a_decision_field_changed(
    scout: Scout, product: dict[str, Any], change: dict[str, Any], is_changed: bool
) -> None:
    product["publishedAt"] = "2026-10-06T12:00:00.000+00:00"
    scout.evaluator.rejected = {EU_PRODUCT: "other"}
    scout.run()
    scout.evaluator.rejected = {}
    scout.evaluator.calls.clear()
    product |= change

    scout.run()

    assert scout.evaluator.keys("triage") == ([[EU_PRODUCT]] if is_changed else [])
    assert scout.statuses() == {EU_PRODUCT: "scored" if is_changed else "triaged_out"}


def test_a_changed_vacancy_is_read_anew(scout: Scout, product: dict[str, Any]) -> None:
    scout.evaluator.rejected = {EU_PRODUCT: "other"}
    scout.run()
    published = scout.vacancies()[EU_PRODUCT].published_at
    product |= salary(90000) | EARLIER | {"descriptionPlain": "Reworded."}

    scout.run()

    vacancy = scout.vacancies()[EU_PRODUCT]
    assert vacancy.salary is not None
    assert vacancy.salary.max == 90000
    assert vacancy.text == "Reworded."
    assert vacancy.published_at == published


def test_a_vacancy_filtered_as_too_old_is_evaluated_once_republished(
    scout: Scout, product: dict[str, Any]
) -> None:
    product["publishedAt"] = "2026-09-01T00:00:00.000+00:00"
    scout.run()
    product |= LATER

    scout.run()

    vacancy = scout.vacancies()[EU_PRODUCT]
    assert vacancy.status == "scored"
    assert vacancy.hard_condition is None


def test_a_changed_vacancy_that_still_breaks_a_hard_condition_is_filtered_again(
    scout: Scout, product: dict[str, Any]
) -> None:
    product["publishedAt"] = "2026-09-01T00:00:00.000+00:00"
    scout.run()
    product |= salary(90000)

    scout.run()

    assert scout.statuses() == {EU_PRODUCT: "filtered"}
    assert scout.evaluator.calls == []


def test_a_changed_duplicate_is_compared_again(
    scout: Scout, product: dict[str, Any]
) -> None:
    add_mirror(scout, product)
    scout.evaluator.decisions = {MIRRORED_PRODUCT: "duplicate"}
    scout.run()
    scout.evaluator.decisions = {}
    scout.evaluator.calls.clear()
    scout.boards.answers[MIRROR_BOARD]["jobs"][0]["location"] = "Portugal"

    scout.run()

    assert offered_keys(scout) == {MIRRORED_PRODUCT: [EU_PRODUCT]}
    assert scout.statuses()[MIRRORED_PRODUCT] == "scored"


def test_a_vacancy_already_scored_stays_seen_when_it_changes(
    scout: Scout, product: dict[str, Any]
) -> None:
    scout.run()
    scout.evaluator.calls.clear()
    product |= salary(90000)

    scout.run()

    assert scout.evaluator.calls == []
    assert scout.statuses() == {EU_PRODUCT: "scored"}


def test_a_vacancy_listed_twice_with_other_fields_is_not_a_changed_one(
    scout: Scout, ashby_linear: dict[str, Any], product: dict[str, Any]
) -> None:
    ashby_linear["jobs"].append(product | {"location": "Portugal"})
    scout.evaluator.rejected = {EU_PRODUCT: "other"}
    scout.run()
    scout.evaluator.calls.clear()

    scout.run()

    assert scout.evaluator.calls == []


def test_a_duplicate_is_evaluated_on_its_own_once_the_earlier_vacancy_is_filtered_unscored(
    scout: Scout, product: dict[str, Any]
) -> None:
    add_mirror(scout, product | LATER)
    product |= EARLIER
    scout.evaluator.decisions = {MIRRORED_PRODUCT: "duplicate"}
    scout.evaluator.failing = {"score"}
    scout.run()
    assert scout.statuses() == {EU_PRODUCT: "triaged", MIRRORED_PRODUCT: "duplicate"}
    scout.evaluator.failing = set()
    scout.evaluator.calls.clear()
    # The earlier vacancy is older than seven days by now, the republished one is not.
    scout.clock.current += timedelta(days=5)

    scout.run()

    assert offered_keys(scout) == {MIRRORED_PRODUCT: []}
    assert scout.statuses() == {EU_PRODUCT: "filtered", MIRRORED_PRODUCT: "scored"}


def test_a_duplicate_of_a_filtered_vacancy_has_to_pass_the_hard_conditions_too(
    scout: Scout, product: dict[str, Any]
) -> None:
    add_mirror(scout, product)
    scout.evaluator.decisions = {MIRRORED_PRODUCT: "duplicate"}
    scout.evaluator.failing = {"score"}
    scout.run()
    scout.clock.current += timedelta(days=30)

    scout.run()

    assert set(scout.statuses().values()) == {"filtered"}


def test_a_vacancy_waiting_for_its_score_gets_the_fields_its_source_lists_now(
    scout: Scout, product: dict[str, Any]
) -> None:
    scout.evaluator.failing = {"score"}
    scout.run()
    scout.evaluator.failing = set()
    scout.evaluator.calls.clear()
    product |= salary(90000)

    scout.run()

    vacancy = scout.vacancies()[EU_PRODUCT]
    assert vacancy.salary is not None
    assert vacancy.status == "scored"
    # It has passed triage already.
    assert scout.evaluator.keys("triage") == []


def test_a_vacancy_waiting_for_its_score_is_not_too_old_once_republished(
    scout: Scout, product: dict[str, Any]
) -> None:
    scout.evaluator.failing = {"score"}
    scout.run()
    scout.evaluator.failing = set()
    scout.clock.current += timedelta(days=10)
    product["publishedAt"] = scout.clock.current.isoformat()

    scout.run()

    assert scout.statuses() == {EU_PRODUCT: "scored"}


@pytest.mark.parametrize(("days", "is_offered"), [(59, True), (61, False)])
def test_a_vacancy_no_source_has_listed_for_60_days_is_not_a_possible_duplicate(
    scout: Scout, product: dict[str, Any], days: int, is_offered: bool
) -> None:
    scout.run()
    scout.boards.answers[LINEAR_BOARD] = {"jobs": []}
    scout.clock.current += timedelta(days=days)
    add_mirror(scout, product | {"publishedAt": scout.clock.current.isoformat()})

    scout.run()

    assert offered_keys(scout)[MIRRORED_PRODUCT] == ([EU_PRODUCT] if is_offered else [])


def test_a_vacancy_found_long_ago_and_still_listed_is_a_possible_duplicate(
    scout: Scout, product: dict[str, Any]
) -> None:
    scout.run()
    scout.clock.current += timedelta(days=90)
    add_mirror(scout, product | {"publishedAt": scout.clock.current.isoformat()})

    scout.run()

    assert offered_keys(scout)[MIRRORED_PRODUCT] == [EU_PRODUCT]
