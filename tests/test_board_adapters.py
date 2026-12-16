"""Each board adapter on recorded answers: a whole board through `run`, one vacancy through `fetch_vacancy`."""

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from cv_job_scout.models import Salary, Vacancy
from cv_job_scout.sources import adapters
from cv_job_scout.sources.config import Board
from tests.conftest import FIXTURES, FakeBoards, Scout


def recorded(name: str) -> Any:
    """A recorded answer: JSON as parsed, XML as text."""
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return json.loads(text) if name.endswith(".json") else text


def board_table(board: Board) -> str:
    table = f'[[board]]\nadapter = "{board.adapter}"\nslug = "{board.slug}"\ncompany = "{board.company}"\n'
    return table + ("eu = true\n" if board.eu else "")


def collect(
    scout: Scout,
    board: Board,
    url: str,
    answer: Any,
    pages: dict[str, Any] | None = None,
) -> dict[str, Vacancy]:
    """The vacancies a run stores when `board` is the only source and answers at `url`.

    `pages` are the answers of the board's vacancies, if it takes a request for each.
    """
    (scout.folder / "sources.toml").write_text(board_table(board), encoding="utf-8")
    scout.boards.answers = {url: answer} | (pages or {})
    assert scout.run().failures == []
    assert scout.boards.requested == list(scout.boards.answers)
    vacancies = scout.vacancies()
    assert {vacancy.source for vacancy in vacancies.values()} == {board.name}
    assert {vacancy.company for vacancy in vacancies.values()} == {board.company}
    return vacancies


TYPEFORM = Board(adapter="greenhouse", slug="typeform", company="Typeform")
TYPEFORM_JOBS = "https://boards-api.greenhouse.io/v1/boards/typeform/jobs"


def test_greenhouse_board(scout: Scout) -> None:
    vacancies = collect(
        scout,
        TYPEFORM,
        f"{TYPEFORM_JOBS}?content=true",
        recorded("greenhouse_typeform.json"),
    )

    assert list(vacancies) == [
        "greenhouse:typeform:7942504",
        "greenhouse:typeform:8185412",
        "greenhouse:typeform:8134637",
    ]
    vacancy = vacancies["greenhouse:typeform:7942504"]
    assert vacancy.url == "https://job-boards.greenhouse.io/typeform/jobs/7942504"
    assert vacancy.title == "Full Stack Developer"
    assert vacancy.location is not None
    assert vacancy.location.startswith("Germany (Remote) ; Ireland (Remote)")
    assert (vacancy.is_remote, vacancy.workplace_type) == (None, None)
    assert vacancy.published_at == datetime(2026, 10, 5, 15, 29, 57, tzinfo=UTC)
    assert vacancy.text.startswith(
        "Who we are\nTypeform is a refreshingly different form builder."
    )
    assert "<" not in vacancy.text
    assert "&amp;" not in vacancy.text


def test_greenhouse_vacancy() -> None:
    answer = recorded("greenhouse_typeform_8134637.json")
    boards = FakeBoards({f"{TYPEFORM_JOBS}/8134637": answer})

    vacancy = adapters.fetch_vacancy(boards.client(), TYPEFORM, "8134637", 30)

    assert vacancy is not None
    assert vacancy.key == "greenhouse:typeform:8134637"
    assert vacancy.title == "Senior Paid Marketing Strategist"
    assert vacancy.text.startswith("Who we are\nTypeform is")


METABASE = Board(adapter="lever", slug="metabase", company="Metabase")
METABASE_POSTINGS = "https://api.lever.co/v0/postings/metabase"
BACKEND = "85f454d8-e795-4978-8a2b-4b8bfa7d7c37"


def test_lever_board(scout: Scout) -> None:
    vacancies = collect(
        scout,
        METABASE,
        f"{METABASE_POSTINGS}?mode=json",
        recorded("lever_metabase.json"),
    )

    assert list(vacancies) == [
        "lever:metabase:ee8203b5-2cf7-4eae-afd6-3f9724761ad9",
        f"lever:metabase:{BACKEND}",
        "lever:metabase:20d0af01-5532-4c22-bf64-474f15b1df05",
    ]
    _, backend, success = vacancies.values()
    assert backend.url == f"https://jobs.lever.co/metabase/{BACKEND}"
    assert backend.title == "Software Engineer (Backend)"
    assert backend.location == "Global Remote"
    assert (backend.is_remote, backend.workplace_type) == (True, "remote")
    assert backend.published_at == datetime(2026, 10, 7, 21, 19, 18, 802000, tzinfo=UTC)
    assert backend.text.startswith("Metabase is the easiest way")
    assert "\n\nAbout You\n- Experience in Clojure (or a strong desire" in backend.text
    assert "Compensation" in backend.text
    assert "<li>" not in backend.text
    assert backend.salary is None
    assert "We offer meaningful equity and a comprehensive US" in success.text
    assert success.salary == Salary(
        min=90000, max=190000, currency="USD", period="year"
    )


def test_lever_eu_board_is_read_from_the_eu_instance(scout: Scout) -> None:
    vacancies = collect(
        scout,
        METABASE.model_copy(update={"eu": True}),
        "https://api.eu.lever.co/v0/postings/metabase?mode=json",
        recorded("lever_metabase.json"),
    )

    assert f"lever:metabase:{BACKEND}" in vacancies


@pytest.mark.parametrize(
    ("stated", "is_remote", "workplace_type"),
    [
        ("onsite", False, "onsite"),
        # As Lever's documentation spells it.
        ("on-site", False, "onsite"),
        ("hybrid", False, "hybrid"),
        ("unspecified", None, None),
    ],
)
def test_lever_workplace_types(
    scout: Scout, stated: str, is_remote: bool | None, workplace_type: str | None
) -> None:
    posting = recorded("lever_metabase.json")[0] | {"workplaceType": stated}

    [vacancy] = collect(
        scout, METABASE, f"{METABASE_POSTINGS}?mode=json", [posting]
    ).values()

    assert (vacancy.is_remote, vacancy.workplace_type) == (is_remote, workplace_type)


def test_an_hourly_lever_rate_is_not_a_salary(scout: Scout) -> None:
    rate = {"min": 30, "max": 40, "currency": "USD", "interval": "per-hour-wage"}
    posting = recorded("lever_metabase.json")[0] | {"salaryRange": rate}

    [vacancy] = collect(
        scout, METABASE, f"{METABASE_POSTINGS}?mode=json", [posting]
    ).values()

    assert vacancy.salary is None


@pytest.mark.parametrize(
    ("eu", "host"), [(False, "api.lever.co"), (True, "api.eu.lever.co")]
)
def test_lever_vacancy(eu: bool, host: str) -> None:
    posting = recorded("lever_metabase_85f454d8.json")
    boards = FakeBoards({f"https://{host}/v0/postings/metabase/{BACKEND}": posting})
    board = METABASE.model_copy(update={"eu": eu})

    vacancy = adapters.fetch_vacancy(boards.client(), board, BACKEND, 30)

    assert vacancy is not None
    assert vacancy.key == f"lever:metabase:{BACKEND}"
    assert vacancy.title == "Software Engineer (Backend)"


BLUEGROUND = Board(adapter="workable", slug="blueground", company="Blueground")
BLUEGROUND_BOARD = (
    "https://apply.workable.com/api/v1/widget/accounts/blueground?details=true"
)
BLUEGROUND_JOBS = "https://apply.workable.com/api/v2/accounts/blueground/jobs"
OPERATIONS = "workable:blueground:DF694D45CA"


def test_workable_board(scout: Scout) -> None:
    vacancies = collect(
        scout, BLUEGROUND, BLUEGROUND_BOARD, recorded("workable_blueground.json")
    )

    assert list(vacancies) == [
        "workable:blueground:407973D643",
        "workable:blueground:B02DA69C8F",
        OPERATIONS,
    ]
    sales, ios, _ = vacancies.values()
    assert ios.url == "https://apply.workable.com/j/B02DA69C8F"
    assert ios.title == "Senior Software Engineer, iOS"
    assert ios.location == "Athens, Attica, Greece"
    assert (ios.is_remote, ios.workplace_type) == (False, None)
    assert ios.published_at == datetime(2026, 10, 7, tzinfo=UTC)
    assert ios.text.startswith("🌍 Redefining how people live\nAt Blueground, we")
    assert "<" not in ios.text
    assert sales.location == "Brazil"
    assert (sales.is_remote, sales.workplace_type) == (True, "remote")


def test_a_workable_vacancy_listed_once_per_country_is_one_vacancy(
    scout: Scout,
) -> None:
    board = recorded("workable_blueground.json")
    ios = board["jobs"][1]
    place = {"country": "Spain", "city": "Madrid", "region": None, "hidden": False}
    hidden = {"country": "Italy", "city": "Rome", "region": None, "hidden": True}
    board["jobs"] = [ios, ios | {"locations": [place, hidden]}]

    [vacancy] = collect(scout, BLUEGROUND, BLUEGROUND_BOARD, board).values()

    assert vacancy.location == "Athens, Attica, Greece; Madrid, Spain"


def test_workable_vacancy() -> None:
    answer = recorded("workable_blueground_DF694D45CA.json")
    boards = FakeBoards({f"{BLUEGROUND_JOBS}/DF694D45CA": answer})

    vacancy = adapters.fetch_vacancy(boards.client(), BLUEGROUND, "DF694D45CA", 30)

    assert vacancy is not None
    assert vacancy.key == OPERATIONS
    assert vacancy.url == "https://apply.workable.com/blueground/j/DF694D45CA/"
    assert vacancy.title == "Field Operations Lead - Apartment Turnovers & Maintenance"
    assert vacancy.location == "New York, United States"
    assert (vacancy.is_remote, vacancy.workplace_type) == (False, "onsite")
    assert vacancy.published_at == datetime(2026, 12, 8, tzinfo=UTC)
    assert vacancy.salary == Salary(min=65000, max=74500, currency="USD", period="year")
    assert vacancy.text.startswith("🌍 Redefining how people live.\nAt Blueground,")
    assert "- Competitive salary and annual performance bonus" in vacancy.text


@pytest.mark.parametrize("board", [TYPEFORM, METABASE, BLUEGROUND])
def test_a_vacancy_its_board_no_longer_has_is_closed(board: Board) -> None:
    assert adapters.fetch_vacancy(FakeBoards().client(), board, "gone", 30) is None


def test_a_vacancy_that_could_not_be_read_is_an_error_not_closed() -> None:
    boards = FakeBoards({f"{TYPEFORM_JOBS}/7942504": 503})

    with pytest.raises(adapters.SourceError, match="HTTP 503"):
        adapters.fetch_vacancy(boards.client(), TYPEFORM, "7942504", 30)


MAYFLOWER = Board(adapter="recruitee", slug="mayflower", company="Mayflower")
CHANNABLE = Board(adapter="recruitee", slug="channable", company="Channable")


def test_recruitee_board(scout: Scout) -> None:
    vacancies = collect(
        scout,
        MAYFLOWER,
        "https://mayflower.recruitee.com/api/offers/",
        recorded("recruitee_mayflower.json"),
    )

    remote = vacancies["recruitee:mayflower:moderation-specialist"]
    assert remote.url == "https://mayflower.recruitee.com/o/moderation-specialist"
    assert remote.title == "Moderation Specialist"
    assert remote.location == "Remote job"
    assert (remote.is_remote, remote.workplace_type) == (True, "remote")
    assert remote.published_at == datetime(2026, 10, 12, 10, 58, 33, tzinfo=UTC)
    assert remote.text.startswith("Mayflower is a technology company building")
    assert "thrive here if you have\n" in remote.text
    assert "<" not in remote.text
    assert remote.salary is None
    onsite = vacancies["recruitee:mayflower:devsecops-1"]
    assert onsite.location == "Limassol, Lemesos, Cyprus"
    assert (onsite.is_remote, onsite.workplace_type) == (False, "onsite")
    hybrid = vacancies["recruitee:mayflower:data-scientist-moderation"]
    assert (hybrid.is_remote, hybrid.workplace_type) == (False, "hybrid")
    # Offered both remote and on site.
    either = vacancies["recruitee:mayflower:content-specialist"]
    assert (either.is_remote, either.workplace_type) == (True, "remote, onsite")


def test_recruitee_salaries(scout: Scout) -> None:
    vacancies = collect(
        scout,
        CHANNABLE,
        "https://channable.recruitee.com/api/offers/",
        recorded("recruitee_channable.json"),
    )

    assert {key: vacancy.salary for key, vacancy in vacancies.items()} == {
        "recruitee:channable:customer-success-manager-france-5": Salary(
            min=3750, max=5250, currency="EUR", period="month"
        ),
        "recruitee:channable:senior-engineering-manager-core": Salary(
            min=100000, max=120000, currency="EUR", period="year"
        ),
        # Stated as 0 to 0 DKK: nobody filled it in.
        "recruitee:channable:open-application-3": None,
    }


SUMSUB = Board(adapter="teamtailor", slug="careers.sumsub.com", company="Sumsub")
SUMSUB_FEED = "https://careers.sumsub.com/jobs.rss"


def test_teamtailor_board(scout: Scout) -> None:
    vacancies = collect(scout, SUMSUB, SUMSUB_FEED, recorded("teamtailor_sumsub.rss"))

    assert list(vacancies) == [
        "teamtailor:careers.sumsub.com:8551273",
        "teamtailor:careers.sumsub.com:8541110",
        "teamtailor:careers.sumsub.com:8499863",
    ]
    billing, _, two_offices = vacancies.values()
    assert billing.url == "https://careers.sumsub.com/jobs/8551273-billing-manager"
    assert billing.title == "Billing Manager"
    assert billing.location == "LATAM (São Paulo, Brazil)"
    assert (billing.is_remote, billing.workplace_type) == (True, "remote")
    assert billing.published_at == datetime(2026, 10, 15, 10, 40, 49, tzinfo=UTC)
    assert billing.text.startswith("Sumsub is the first AI-powered trust")
    assert "Ensure accurate and timely issuance of invoices" in billing.text
    assert "<" not in billing.text
    assert "&amp;" not in billing.text
    assert (
        two_offices.location
        == "EU (London, United Kingdom); Multiple locations (Limassol, Cyprus)"
    )


@pytest.mark.parametrize(
    ("status", "place", "is_remote", "workplace_type"),
    [
        ("hybrid", "LATAM", False, "hybrid"),
        ("none", "LATAM", None, None),
        ("none", "Remote US", True, "remote"),
    ],
)
def test_teamtailor_workplace_types(
    scout: Scout,
    status: str,
    place: str,
    is_remote: bool | None,
    workplace_type: str | None,
) -> None:
    feed = recorded("teamtailor_sumsub.rss")
    feed = feed.replace("<remoteStatus>fully", f"<remoteStatus>{status}")
    feed = feed.replace("<tt:name>LATAM", f"<tt:name>{place}")

    vacancies = collect(scout, SUMSUB, SUMSUB_FEED, feed)

    billing = vacancies["teamtailor:careers.sumsub.com:8551273"]
    assert (billing.is_remote, billing.workplace_type) == (is_remote, workplace_type)


VIVID = Board(adapter="personio", slug="vivid", company="Vivid Money")
VIVID_FEED = "https://vivid.jobs.personio.de/xml?language=en"
SEEZ = Board(adapter="personio", slug="seez", company="Seez")


def test_personio_board(scout: Scout) -> None:
    vacancies = collect(scout, VIVID, VIVID_FEED, recorded("personio_vivid.xml"))

    assert len(vacancies) == 4
    manager = vacancies["personio:vivid:2836679"]
    assert manager.url == "https://vivid.jobs.personio.de/job/2836679"
    assert manager.title == "Key Account Manager (German speaking)"
    assert (
        manager.location
        == "Barcelona; Berlin; Remote; Serbia; Germany; Hamburg; München; Frankfurt"
    )
    assert (manager.is_remote, manager.workplace_type) == (True, "remote, onsite")
    assert manager.published_at == datetime(2026, 10, 9, 17, 13, 56, tzinfo=UTC)
    assert manager.text.startswith("About The Role\nVivid Money is redefining how")
    assert "\n\nYour Mission\n" in manager.text
    assert "<" not in manager.text
    assert manager.salary == Salary(min=50000, max=75000, currency="EUR", period="year")
    # An office that is not "Remote" says nothing of remote work.
    paris = vacancies["personio:vivid:2825891"]
    assert (paris.location, paris.is_remote, paris.workplace_type) == (
        "Paris",
        None,
        None,
    )
    assert vacancies["personio:vivid:2818897"].salary == Salary(
        min=80000, max=None, currency="EUR", period="year"
    )
    assert vacancies["personio:vivid:2781380"].salary is None


def test_personio_additional_offices(scout: Scout) -> None:
    [designer] = collect(
        scout,
        SEEZ,
        "https://seez.jobs.personio.de/xml?language=en",
        recorded("personio_seez.xml"),
    ).values()

    assert designer.location == "Around the world!; UAE"


@pytest.mark.parametrize(
    ("board", "url", "answer", "error"),
    [
        (SUMSUB, SUMSUB_FEED, "<rss><channel><item>", "ParseError"),
        (VIVID, VIVID_FEED, "<workzag-jobs><position>", "ParseError"),
        # Another page in place of the feed must not pass for an empty board.
        (SUMSUB, SUMSUB_FEED, "<html></html>", "expected <rss>, got <html>"),
        (VIVID, VIVID_FEED, "<html></html>", "expected <workzag-jobs>, got <html>"),
        (
            VIVID,
            VIVID_FEED,
            "<workzag-jobs><position><id>1</id></position></workzag-jobs>",
            "<position> without <name>",
        ),
    ],
)
def test_a_feed_that_does_not_parse_fails_its_board(
    scout: Scout, board: Board, url: str, answer: str, error: str
) -> None:
    (scout.folder / "sources.toml").write_text(board_table(board), encoding="utf-8")
    scout.boards.answers = {url: answer}

    [failure] = scout.run().failures

    assert failure.startswith(f"{board.name}: unexpected answer: ")
    assert error in failure


@pytest.mark.parametrize("accepted", ["remote", "onsite"])
@pytest.mark.parametrize(
    ("board", "url", "fixture", "key"),
    [
        (
            MAYFLOWER,
            "https://mayflower.recruitee.com/api/offers/",
            "recruitee_mayflower.json",
            "recruitee:mayflower:content-specialist",
        ),
        (VIVID, VIVID_FEED, "personio_vivid.xml", "personio:vivid:2836679"),
    ],
)
def test_a_vacancy_open_both_remotely_and_on_site_suits_either_candidate(
    scout: Scout, board: Board, url: str, fixture: str, key: str, accepted: str
) -> None:
    profile = scout.folder / "profile.toml"
    text = profile.read_text(encoding="utf-8")
    profile.write_text(
        text.replace("max_age_days = 7", f'workplace_types = ["{accepted}"]'),
        encoding="utf-8",
    )

    vacancies = collect(scout, board, url, recorded(fixture))

    assert vacancies[key].hard_condition is None


SCENTBIRD = Board(adapter="rippling", slug="scentbird", company="Scentbird")
SCENTBIRD_JOBS = "https://api.rippling.com/platform/api/ats/v1/board/scentbird/jobs"
CLERK = "40a18511-0ec0-4804-af51-846fd6b85e73"
PAYMENTS = "22292490-c259-475c-82a8-f044a507e753"


def scentbird_pages() -> dict[str, Any]:
    return {
        f"{SCENTBIRD_JOBS}/{uuid}": recorded(f"rippling_scentbird_{uuid[:8]}.json")
        for uuid in (CLERK, PAYMENTS)
    }


def test_rippling_board(scout: Scout) -> None:
    vacancies = collect(
        scout,
        SCENTBIRD,
        SCENTBIRD_JOBS,
        recorded("rippling_scentbird.json"),
        scentbird_pages(),
    )

    assert list(vacancies) == [
        f"rippling:scentbird:{CLERK}",
        f"rippling:scentbird:{PAYMENTS}",
    ]
    clerk, payments = vacancies.values()
    assert payments.url == f"https://ats.rippling.com/scentbird/jobs/{PAYMENTS}"
    assert payments.title == "Senior Product Manager, Payments Optimization"
    assert payments.location == "Remote (Outside the US)"
    assert (payments.is_remote, payments.workplace_type) == (True, "remote")
    assert payments.published_at == datetime(
        2026, 10, 12, 11, 9, 17, 922000, tzinfo=UTC
    )
    assert payments.text.startswith("Senior Product Manager, Payments Optimization\n")
    assert "\n\nAbout Scentbird\nScentbird inspires fragrance" in payments.text
    assert "<" not in payments.text
    assert payments.salary is None
    # A place that does not say Remote says nothing of remote work.
    assert (clerk.location, clerk.is_remote, clerk.workplace_type) == (
        "Somerset, NJ",
        None,
        None,
    )


def test_a_rippling_vacancy_listed_once_per_place_is_one_vacancy(scout: Scout) -> None:
    job = recorded("rippling_scentbird.json")[0]
    places = [{"label": "Austria"}, {"label": " Remote (EU)"}]

    [vacancy] = collect(
        scout,
        SCENTBIRD,
        SCENTBIRD_JOBS,
        [job | {"workLocation": place} for place in places],
        {f"{SCENTBIRD_JOBS}/{CLERK}": scentbird_pages()[f"{SCENTBIRD_JOBS}/{CLERK}"]},
    ).values()

    assert vacancy.location == "Austria; Remote (EU)"
    assert (vacancy.is_remote, vacancy.workplace_type) == (True, "remote, onsite")


def pay_range(start: float, end: float, **changes: str) -> dict[str, Any]:
    return {
        "location": "US",
        "currency": "USD",
        "frequency": "YEAR",
        "rangeStart": start,
        "rangeEnd": end,
        "isRemote": False,
    } | changes


@pytest.mark.parametrize(
    ("ranges", "salary"),
    [
        # One range per pay zone.
        (
            [pay_range(58320, 92000), pay_range(55080, 87000)],
            Salary(min=55080, max=92000, currency="USD", period="year"),
        ),
        # The top of a zone that states none may be higher than the others'.
        (
            [pay_range(58320, 92000), pay_range(55080, 0)],
            Salary(min=55080, max=None, currency="USD", period="year"),
        ),
        ([pay_range(20, 30, frequency="HOUR")], None),
        # Amounts in different currencies cannot be joined.
        ([pay_range(58320, 92000), pay_range(50000, 80000, currency="EUR")], None),
    ],
)
def test_rippling_salaries(
    scout: Scout, ranges: list[dict[str, Any]], salary: Salary | None
) -> None:
    url = f"{SCENTBIRD_JOBS}/{CLERK}"

    [vacancy] = collect(
        scout,
        SCENTBIRD,
        SCENTBIRD_JOBS,
        recorded("rippling_scentbird.json")[:1],
        {url: scentbird_pages()[url] | {"payRangeDetails": ranges}},
    ).values()

    assert vacancy.salary == salary


FIELD_MATERIALS = Board(
    adapter="freshteam", slug="fieldmaterials", company="Field Materials"
)
FIELD_MATERIALS_JOBS = "https://fieldmaterials.freshteam.com/hire/widgets/jobs.json"


def test_freshteam_board(scout: Scout) -> None:
    vacancies = collect(
        scout,
        FIELD_MATERIALS,
        FIELD_MATERIALS_JOBS,
        recorded("freshteam_fieldmaterials.json"),
    )

    assert len(vacancies) == 3
    engineer = vacancies["freshteam:fieldmaterials:bjoJMa9Cqgfh"]
    assert engineer.url == "https://fieldmaterials.com/careers?jobId=bjoJMa9Cqgfh"
    assert engineer.title == "Solutions Engineer (Remote)"
    # It names no places to work from, so its branch stands in.
    assert engineer.location == "San Francisco, United States of America"
    assert (engineer.is_remote, engineer.workplace_type) == (True, "remote")
    assert engineer.published_at == datetime(2026, 6, 4, 18, 3, 45, tzinfo=UTC)
    assert engineer.text.startswith(
        "About Field Materials AI\nField Materials develops"
    )
    assert "<" not in engineer.text
    assert engineer.salary is None
    lead = vacancies["freshteam:fieldmaterials:2IT4uRepRWT1"]
    assert lead.location == "Cluj-Napoca, Romania | Bucharest, Romania"


def test_a_freshteam_vacancy_in_an_office_is_placed_by_its_branch(scout: Scout) -> None:
    board = recorded("freshteam_fieldmaterials.json")
    for job in board["jobs"]:
        job["remote"] = False

    vacancies = collect(scout, FIELD_MATERIALS, FIELD_MATERIALS_JOBS, board)

    lead = vacancies["freshteam:fieldmaterials:2IT4uRepRWT1"]
    assert lead.location == "San Francisco, United States of America"
    # The widget does not tell hybrid from onsite.
    assert (lead.is_remote, lead.workplace_type) == (False, None)


def test_hidden_and_deleted_freshteam_jobs_are_not_vacancies(scout: Scout) -> None:
    board = recorded("freshteam_fieldmaterials.json")
    shown, hidden, deleted = board["jobs"]
    shown["show_position_in_portal"] = True
    hidden["show_position_in_portal"] = False
    deleted["deleted"] = True

    vacancies = collect(scout, FIELD_MATERIALS, FIELD_MATERIALS_JOBS, board)

    assert list(vacancies) == [f"freshteam:fieldmaterials:{shown['unique_id']}"]


READYMAG = Board(adapter="bamboohr", slug="readymag", company="Readymag")
READYMAG_LIST = "https://readymag.bamboohr.com/careers/list"
READYMAG_QA = "https://readymag.bamboohr.com/careers/82/detail"


def test_bamboohr_board(scout: Scout) -> None:
    vacancies = collect(
        scout,
        READYMAG,
        READYMAG_LIST,
        recorded("bamboohr_readymag.json"),
        {READYMAG_QA: recorded("bamboohr_readymag_82.json")},
    )

    assert list(vacancies) == ["bamboohr:readymag:82"]
    [qa] = vacancies.values()
    assert qa.url == "https://readymag.bamboohr.com/careers/82"
    assert qa.title == "QA Engineer"
    assert qa.location is None
    assert (qa.is_remote, qa.workplace_type) == (True, "remote")
    assert qa.published_at == datetime(2026, 8, 31, tzinfo=UTC)
    assert qa.text.startswith("QA engineer\nWe")
    assert "<" not in qa.text
    assert qa.salary is None


def test_a_bamboohr_vacancy_marked_remote_is_remote_whatever_its_location_type(
    scout: Scout,
) -> None:
    board = recorded("bamboohr_readymag.json")
    board["result"][0] |= {"isRemote": True, "locationType": "0"}
    pages = {READYMAG_QA: recorded("bamboohr_readymag_82.json")}

    [vacancy] = collect(scout, READYMAG, READYMAG_LIST, board, pages).values()

    assert vacancy.is_remote is True


@pytest.mark.parametrize(
    ("location_type", "is_remote", "workplace_type"),
    [("0", False, "onsite"), ("2", None, None)],
)
def test_bamboohr_places_and_stated_pay(
    scout: Scout, location_type: str, is_remote: bool | None, workplace_type: str | None
) -> None:
    board = recorded("bamboohr_readymag.json")
    board["result"][0] |= {
        "locationType": location_type,
        "atsLocation": {"country": "Germany", "state": "Berlin", "city": "Berlin"},
    }
    detail = recorded("bamboohr_readymag_82.json")
    detail["result"]["jobOpening"]["compensation"] = "55-70k"

    [vacancy] = collect(
        scout, READYMAG, READYMAG_LIST, board, {READYMAG_QA: detail}
    ).values()

    assert vacancy.location == "Berlin, Germany"
    assert (vacancy.is_remote, vacancy.workplace_type) == (is_remote, workplace_type)
    # Free text, without a currency or a period: the model reads it.
    assert vacancy.salary is None
    assert vacancy.text.endswith("\n\nCompensation: 55-70k")


SDG = Board(
    adapter="breezy",
    slug="social-discovery-ventures",
    company="Social Discovery Group",
)
SDG_SITE = "https://social-discovery-ventures.breezy.hr"
SDG_KEY = "breezy:social-discovery-ventures"
FRONTEND_PAGE = f"{SDG_SITE}/p/bbc1969297a801-senior-frontend-developer"


def sdg_pages(jobs: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        job["url"]: recorded(f"breezy_social-discovery-ventures_{job['id'][:8]}.html")
        for job in jobs
    }


def sdg_frontend() -> dict[str, Any]:
    jobs = recorded("breezy_social-discovery-ventures.json")
    return next(job for job in jobs if job["url"] == FRONTEND_PAGE)


def job_posting_page(**fields: Any) -> str:
    posting = {"@type": "JobPosting", "description": "<p>Build things.</p>"} | fields
    return f'<script type="application/ld+json">{json.dumps(posting)}</script>'


def test_breezy_board(scout: Scout) -> None:
    jobs = recorded("breezy_social-discovery-ventures.json")

    vacancies = collect(scout, SDG, f"{SDG_SITE}/json", jobs, sdg_pages(jobs))

    assert len(vacancies) == 3
    frontend = vacancies[f"{SDG_KEY}:bbc1969297a801"]
    assert frontend.url == FRONTEND_PAGE
    assert frontend.title == "Senior Frontend Developer"
    assert (
        frontend.location
        == "Worldwide; Serbia; Spain; Georgia (Fully remote, no location restrictions)"
    )
    assert (frontend.is_remote, frontend.workplace_type) == (True, "remote")
    assert frontend.published_at == datetime(
        2026, 11, 10, 14, 0, 19, 857000, tzinfo=UTC
    )
    assert frontend.text.startswith("Social Discovery Group (SDG) is a group of")
    assert "<" not in frontend.text
    assert frontend.salary is None
    onsite = vacancies[f"{SDG_KEY}:6f8c9a133e0e01"]
    assert (onsite.location, onsite.is_remote, onsite.workplace_type) == (
        "Serbia; Spain",
        False,
        "onsite",
    )
    # Breezy marks hybrid vacancies remote too.
    hybrid = vacancies[f"{SDG_KEY}:183cf3db914901"]
    assert (hybrid.location, hybrid.is_remote, hybrid.workplace_type) == (
        "San-Francisco, CA",
        False,
        "hybrid",
    )


def test_a_breezy_page_without_a_job_posting_gives_its_description_block(
    scout: Scout,
) -> None:
    jobs = [
        job
        for job in recorded("breezy_social-discovery-ventures.json")
        if job["id"] == "183cf3db914901"
    ]
    [page] = sdg_pages(jobs).values()
    assert "JobPosting" not in page

    [vacancy] = collect(scout, SDG, f"{SDG_SITE}/json", jobs, sdg_pages(jobs)).values()

    assert vacancy.text.startswith("Social Discovery Group (SDG) is on the mission to")
    assert vacancy.text.endswith("Sounds good? Join us now!")
    assert "<" not in vacancy.text


@pytest.mark.parametrize(
    ("others", "is_remote", "workplace_type"),
    [
        ([("hybrid", True)], True, "remote, hybrid"),
        ([(None, False)], True, "remote, onsite"),
        # A kind of remote work the adapter does not know: there is no telling what else is offered.
        ([("remote-someday", True)], True, None),
    ],
)
def test_breezy_places_of_different_kinds(
    scout: Scout,
    others: list[tuple[str | None, bool]],
    is_remote: bool | None,
    workplace_type: str | None,
) -> None:
    job = sdg_frontend()
    job["locations"] = job["locations"][:1] + [
        {
            "name": "Berlin, DE",
            "is_remote": marked,
            "remote_details": {"value": value, "label": "Other"} if value else None,
        }
        for value, marked in others
    ]

    [vacancy] = collect(
        scout, SDG, f"{SDG_SITE}/json", [job], sdg_pages([job])
    ).values()

    assert (
        vacancy.location
        == "Worldwide; Berlin, DE (Fully remote, no location restrictions)"
    )
    assert (vacancy.is_remote, vacancy.workplace_type) == (is_remote, workplace_type)


@pytest.mark.parametrize(
    ("unit", "salary"),
    [
        ("YEAR", Salary(min=40000, max=50000, currency="USD", period="year")),
        ("HOUR", None),
    ],
)
def test_breezy_salaries(scout: Scout, unit: str, salary: Salary | None) -> None:
    job = sdg_frontend() | {"salary": "$40,000 / year"}
    page = job_posting_page(
        baseSalary={
            "@type": "MonetaryAmount",
            "currency": "USD",
            "value": {
                "@type": "QuantitativeValue",
                "unitText": unit,
                "minValue": 40000,
                "maxValue": 50000,
            },
        }
    )

    [vacancy] = collect(
        scout, SDG, f"{SDG_SITE}/json", [job], {FRONTEND_PAGE: page}
    ).values()

    assert vacancy.salary == salary
    assert vacancy.text == "Build things.\n\nSalary: $40,000 / year"


BIKKY = Board(adapter="gem", slug="bikky", company="Bikky")
BIKKY_POSTS = "https://api.gem.com/job_board/v0/bikky/job_posts/"
MANAGER = "am9icG9zdDrig2-gSSfERF_im4MwYESW"


def test_gem_board(scout: Scout) -> None:
    vacancies = collect(scout, BIKKY, BIKKY_POSTS, recorded("gem_bikky.json"))

    assert len(vacancies) == 2
    manager = vacancies[f"gem:bikky:{MANAGER}"]
    assert manager.url == f"https://jobs.gem.com/bikky/{MANAGER}"
    assert manager.title == "Engineering Manager"
    assert manager.location == "New York, United States"
    assert (manager.is_remote, manager.workplace_type) == (False, "hybrid")
    assert manager.published_at == datetime(2026, 10, 8, 16, 45, 12, 280000, tzinfo=UTC)
    assert manager.text.startswith("About Bikky\nRestaurants are the heart of our")
    assert "<" not in manager.text
    assert manager.salary is None
    designer = vacancies["gem:bikky:am9icG9zdDrP5IqcZu0IhY1Emnex5eON"]
    assert (designer.is_remote, designer.workplace_type) == (False, "onsite")


def test_a_gem_vacancy_is_placed_by_its_location_and_every_office(scout: Scout) -> None:
    post = recorded("gem_bikky.json")[0] | {
        "location_type": "remote",
        "location": {"name": "United States"},
        "offices": [
            {"location": {"name": "United States"}},
            {"location": {"name": "Toronto, Canada"}},
        ],
    }

    [vacancy] = collect(scout, BIKKY, BIKKY_POSTS, [post]).values()

    assert vacancy.location == "United States; Toronto, Canada"
    assert (vacancy.is_remote, vacancy.workplace_type) == (True, "remote")


def without_text(board: Board) -> dict[str, Any]:
    """The board's answers with one vacancy that has no description."""
    if board is SCENTBIRD:
        return {
            SCENTBIRD_JOBS: recorded("rippling_scentbird.json")[:1],
            f"{SCENTBIRD_JOBS}/{CLERK}": {"description": {"role": "<p> </p>"}},
        }
    if board is READYMAG:
        detail = recorded("bamboohr_readymag_82.json")
        detail["result"]["jobOpening"]["description"] = "<p></p>"
        return {
            READYMAG_LIST: recorded("bamboohr_readymag.json"),
            READYMAG_QA: detail,
        }
    if board is SDG:
        return {
            f"{SDG_SITE}/json": [sdg_frontend()],
            FRONTEND_PAGE: "<html><title>Senior Frontend Developer</title></html>",
        }
    return {BIKKY_POSTS: [recorded("gem_bikky.json")[0] | {"content": None}]}


@pytest.mark.parametrize("board", [SCENTBIRD, READYMAG, SDG, BIKKY])
def test_a_vacancy_without_a_description_fails_its_board(
    scout: Scout, board: Board
) -> None:
    (scout.folder / "sources.toml").write_text(board_table(board), encoding="utf-8")
    scout.boards.answers = without_text(board)

    [failure] = scout.run().failures

    assert failure.startswith(f"{board.name}: unexpected answer: ValueError: ")
    assert failure.endswith("without a description")
    assert scout.vacancies() == {}


def test_a_vacancy_that_does_not_load_fails_its_board(scout: Scout) -> None:
    (scout.folder / "sources.toml").write_text(board_table(SCENTBIRD), encoding="utf-8")
    scout.boards.answers = {
        SCENTBIRD_JOBS: recorded("rippling_scentbird.json")
    } | scentbird_pages()
    scout.boards.answers[f"{SCENTBIRD_JOBS}/{PAYMENTS}"] = 500

    assert scout.run().failures == ["rippling:scentbird: HTTP 500"]

    assert scout.vacancies() == {}
