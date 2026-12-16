"""Each aggregator on recorded answers, through `run`. Every vacancy names its own company."""

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from cv_job_scout.models import Salary, Vacancy
from tests.conftest import FIXTURES, Scout

HN = '[[aggregator]]\nadapter = "hn"\n'
HN_SEARCH = (
    "https://hn.algolia.com/api/v1/search_by_date"
    "?tags=story%2Cauthor_whoishiring&hitsPerPage=10"
)
HN_THREAD = "https://hn.algolia.com/api/v1/items/49922569"
PRAIRIELEARN, SIDEKICK, COMPLAINT, JOB_SEEKER = (
    "hn:49922584",
    "hn:49922609",
    "hn:49924849",
    "hn:49945634",
)

REMOTIVE = (
    '[[aggregator]]\nadapter = "remotive"\nparams = { category = "software-dev" }\n'
)
REMOTIVE_JOBS = "https://remotive.com/api/remote-jobs?category=software-dev"

HIMALAYAS = '[[aggregator]]\nadapter = "himalayas"\nparams = { q = "engineer", sort = "recent" }\n'
HIMALAYAS_SEARCH = "https://himalayas.app/jobs/api/search?q=engineer&sort=recent&page="


def recorded(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def hn_answers() -> dict[str, Any]:
    return {
        HN_SEARCH: recorded("hn_search.json"),
        HN_THREAD: recorded("hn_thread.json"),
    }


def himalayas_answers() -> dict[str, Any]:
    return {
        f"{HIMALAYAS_SEARCH}{page}": recorded(f"himalayas_page{page}.json")
        for page in (1, 2)
    }


def poll(scout: Scout, sources: str, answers: dict[str, Any]) -> list[str]:
    """Run with these sources only, on a day when the recorded vacancies are fresh. Returns the failures."""
    (scout.folder / "sources.toml").write_text(sources, encoding="utf-8")
    scout.boards.answers = answers
    scout.clock.current = datetime(2026, 10, 4, 9, 0, tzinfo=UTC)
    return scout.run().failures


def collect(scout: Scout, sources: str, answers: dict[str, Any]) -> dict[str, Vacancy]:
    """The vacancies of a run that asks for each of the answers once, in order."""
    assert poll(scout, sources, answers) == []
    assert scout.boards.requested == list(answers)
    return scout.vacancies()


def test_hn_comments_of_the_newest_who_is_hiring_thread_are_vacancies(
    scout: Scout,
) -> None:
    answers = hn_answers()
    answers[HN_SEARCH]["hits"].reverse()

    vacancies = collect(scout, HN, answers)

    # Without the replies and a deleted comment.
    assert list(vacancies) == [PRAIRIELEARN, SIDEKICK, COMPLAINT, JOB_SEEKER]
    assert {vacancy.source for vacancy in vacancies.values()} == {"hn"}
    vacancy = vacancies[PRAIRIELEARN]
    assert vacancy.url == "https://news.ycombinator.com/item?id=49922584"
    assert vacancy.company == "PrairieLearn"
    assert vacancy.title == "Full-Stack Software Engineer"
    assert vacancy.published_at == datetime(2026, 10, 1, 15, 2, 37, tzinfo=UTC)
    assert vacancy.text.startswith(
        "PrairieLearn (Remote US) — Full-Stack Software Engineer — TypeScript / Postgres / React / AI\n"
        "PrairieLearn (https://www.prairielearn.com) is an open-source"
    )
    assert vacancies[SIDEKICK].company == "Sidekick Labs"


def test_triage_drops_an_hn_comment_that_is_no_vacancy(scout: Scout) -> None:
    scout.evaluator.rejected = {COMPLAINT: "not_vacancy", JOB_SEEKER: "not_vacancy"}

    vacancies = collect(scout, HN, hn_answers())

    assert scout.evaluator.keys("triage") == [
        [PRAIRIELEARN, SIDEKICK, COMPLAINT, JOB_SEEKER]
    ]
    assert scout.evaluator.keys("score") == [[PRAIRIELEARN, SIDEKICK]]
    assert scout.statuses() == {
        PRAIRIELEARN: "scored",
        SIDEKICK: "scored",
        COMPLAINT: "triaged_out",
        JOB_SEEKER: "triaged_out",
    }
    complaint = vacancies[COMPLAINT]
    assert complaint.title == "there used to be 800+ posts here :("
    assert complaint.company == ""


def test_a_vacancy_without_a_company_is_listed_by_its_title(scout: Scout) -> None:
    scout.evaluator.scores = {COMPLAINT: 90}

    collect(scout, HN, hn_answers())

    [archived] = (scout.folder / "digests").iterdir()
    assert (
        "**🟢 90 · [there used to be 800+ posts here :(]"
        "(https://news.ycombinator.com/item?id=49924849)**"
    ) in archived.read_text(encoding="utf-8")


def test_hn_without_a_who_is_hiring_thread_fails(scout: Scout) -> None:
    answers = hn_answers()
    search = answers[HN_SEARCH]
    search["hits"] = [hit for hit in search["hits"] if "hiring?" not in hit["title"]]

    assert poll(scout, HN, answers) == [
        'hn: unexpected answer: ValueError: no "Ask HN: Who is hiring?" thread among the latest ones'
    ]


def hn_comment(scout: Scout, text: str) -> Vacancy:
    """The vacancy of a thread's only comment."""
    answers = hn_answers()
    thread = answers[HN_THREAD]
    thread["children"] = [thread["children"][0] | {"text": text}]
    return collect(scout, HN, answers)[PRAIRIELEARN]


@pytest.mark.parametrize(
    ("header", "company", "title"),
    [
        (
            "General Intelligence | https://www.generalintelligenceholdings.com | Founding CTO | REMOTE (UK hours)",
            "General Intelligence",
            "Founding CTO",
        ),
        (
            "Sidekick Labs | Senior SWE, R&amp;D Engineer, Intelligence Engineer | REMOTE (US Timezones) | Full-time",
            "Sidekick Labs",
            "Senior SWE, R&D Engineer, Intelligence Engineer",
        ),
        (
            "Ambito (ambito.io) — Founding AI Engineer / Equity Partner — Remote but Boston based only",
            "Ambito",
            "Founding AI Engineer / Equity Partner",
        ),
        (
            "Mainmatter (https://mainmatter.com/rust-consulting/) | REMOTE (EU) | Lead Rust Engineering Consultant",
            "Mainmatter",
            "Lead Rust Engineering Consultant",
        ),
        (
            "AREO | On-site in Bremen, Germany | Full-Time | Role: Head of Robotics",
            "AREO",
            "Head of Robotics",
        ),
        (
            "Albs | Freiburg, Germany | ONSITE or HYBRID | Member of Technical Staff (Senior / Staff)",
            "Albs",
            "Member of Technical Staff (Senior / Staff)",
        ),
        (
            "Uncountable | NY, SF, London | Full-Stack Engineering https://www.uncountable.com/hiring/hn",
            "Uncountable",
            "Full-Stack Engineering",
        ),
        (
            "Column (https://column.com) | ONSITE | Software Engineers (Backend, Infra) | Forward-deployed Engineers",
            "Column",
            "Software Engineers (Backend, Infra) | Forward-deployed Engineers",
        ),
        (
            "Solace Health | Multiple Engineering Roles | REMOTE (US) | Full-time",
            "Solace Health",
            "Multiple Engineering Roles",
        ),
        ("Acme | Remote Senior Engineer | US", "Acme", "Senior Engineer"),
        (
            "Acme | Remote-first Senior Engineer | US",
            "Acme",
            "Remote-first Senior Engineer",
        ),
        ("Acme https://acme.com | Remote, Senior Engineer", "Acme", "Senior Engineer"),
        (
            "Acme | Senior Engineer (https://acme.com/jobs) | Remote",
            "Acme",
            "Senior Engineer",
        ),
        # No part names a role.
        (
            "Curai | Remote (US) | Full-time | https://curaihealth.com",
            "Curai",
            "Curai | Remote (US) | Full-time | https://curaihealth.com",
        ),
        # No parts.
        (
            "We are hiring a Senior Engineer to build our platform in Berlin",
            "",
            "We are hiring a Senior Engineer to build our platform in Berlin",
        ),
    ],
)
def test_hn_company_and_title_come_from_the_header(
    scout: Scout, header: str, company: str, title: str
) -> None:
    vacancy = hn_comment(scout, f"{header}<p>About us.")

    assert (vacancy.company, vacancy.title) == (company, title)


@pytest.mark.parametrize(
    ("header", "dropped"),
    [
        ("Acme | Backend Engineer | Engineering Manager | Remote", None),
        ("Acme | Java Developer | Engineering Manager | React Developer", None),
        ("Acme | Product Manager | Engineering Manager", "title_stop_words"),
        ("Acme | Engineering Manager | Java Developer", "title_stop_words"),
        ("Acme | Engineering Manager | Remote", "title_stop_words"),
    ],
)
def test_an_hn_comment_is_dropped_by_its_title_only_if_no_role_fits(
    scout: Scout, header: str, dropped: str | None
) -> None:
    with (scout.folder / "profile.toml").open("a", encoding="utf-8") as profile:
        # The profile ends with its [hard_conditions].
        profile.write('\ntitle_stop_words = ["manager"]\ntitle_stop_stack = ["Java"]\n')

    vacancy = hn_comment(scout, f"{header}<p>About us.")

    assert vacancy.hard_condition == dropped


def test_a_long_hn_header_is_cut(scout: Scout) -> None:
    vacancy = hn_comment(scout, f"We are hiring {'very ' * 100}much.<p>About us.")

    assert vacancy.title.startswith("We are hiring very")
    assert vacancy.title.endswith("very…")
    assert len(vacancy.title) <= 150
    assert "much." in vacancy.text


def test_an_hn_comment_without_text_does_not_fail_the_thread(scout: Scout) -> None:
    answers = hn_answers()
    answers[HN_THREAD]["children"][0]["text"] = "<p> </p>"

    assert list(collect(scout, HN, answers)) == [SIDEKICK, COMPLAINT, JOB_SEEKER]


def test_remotive_jobs_are_vacancies(scout: Scout) -> None:
    answers = {REMOTIVE_JOBS: recorded("remotive_software-dev.json")}

    vacancies = collect(scout, REMOTIVE, answers)

    assert list(vacancies) == [
        "remotive:2091133",
        "remotive:2091141",
        "remotive:2091131",
    ]
    assert [vacancy.company for vacancy in vacancies.values()] == [
        "Lemon.io",
        "KoboToolbox",
        "Lemon.io",
    ]
    react, frontend, _ = vacancies.values()
    assert react.source == "remotive"
    assert (
        react.url
        == "https://remotive.com/remote-jobs/software-development/senior-react-full-stack-developer-2091133"
    )
    assert react.title == "Senior React Full-stack Developer"
    assert react.location == "Europe, USA, Canada, APAC"
    assert (react.is_remote, react.workplace_type) == (True, "remote")
    assert react.published_at == datetime(2026, 10, 2, 13, 30, 6, tzinfo=UTC)
    assert react.text.startswith(
        "Job type: full_time\n\nAre you a talented Senior Developer"
    )
    assert "<p>" not in react.text
    # Free text, so only the model reads it.
    assert frontend.text.startswith("Job type: full_time\nSalary: $90k - $105k\n\n")
    assert frontend.salary is None


def test_himalayas_jobs_are_vacancies_read_until_a_short_page(scout: Scout) -> None:
    vacancies = collect(scout, HIMALAYAS, himalayas_answers())

    assert len(vacancies) == 22
    assert {vacancy.source for vacancy in vacancies.values()} == {"himalayas"}
    slug = "tether-operations-limited/jobs/product-engineering-lead-keet-100-remote-worldwide"
    lead = vacancies[f"himalayas:{slug}"]
    assert lead.url == f"https://himalayas.app/companies/{slug}"
    assert lead.company == "Tether Operations Limited"
    assert lead.title == "Product Engineering Lead, Keet (100% Remote, Worldwide)"
    assert lead.location is None
    assert (lead.is_remote, lead.workplace_type) == (True, "remote")
    assert lead.published_at == datetime.fromtimestamp(1791618022, UTC)
    assert lead.text.startswith("Employment type: Full Time\n\nJoin Tether and Shape")
    assert lead.salary is None

    by_title = {vacancy.title: vacancy for vacancy in vacancies.values()}
    platform = by_title["Platform Engineer - Commercial Services Tools"]
    assert platform.company == "Veeva Systems"
    assert platform.location == "Hungary"
    assert platform.salary == Salary(
        min=14000000, max=24000000, currency="HUF", period="year"
    )
    assert "Time zones: UTC+1\n" in platform.text
    # An hourly rate and the time zones are left to the model.
    hourly = by_title["Product Engineer (PM)"]
    assert hourly.salary is None
    assert hourly.text.startswith(
        "Employment type: Full Time\nSalary: 23-34 USD hourly\nTime zones: UTC"
    )


def test_himalayas_is_read_for_three_pages_at_most(scout: Scout) -> None:
    full = recorded("himalayas_page1.json")

    assert (
        poll(scout, HIMALAYAS, {f"{HIMALAYAS_SEARCH}{n}": full for n in range(9)}) == []
    )

    assert scout.boards.requested == [f"{HIMALAYAS_SEARCH}{n}" for n in (1, 2, 3)]


def test_searches_of_one_aggregator_with_different_labels_are_separate_sources(
    scout: Scout,
) -> None:
    page = recorded("himalayas_page2.json")
    ai = HIMALAYAS.replace('q = "engineer"', 'q = "ai"') + 'label = "ai"\n'
    ai_search = f"{HIMALAYAS_SEARCH.replace('engineer', 'ai')}1"

    failures = poll(
        scout, HIMALAYAS + ai, {f"{HIMALAYAS_SEARCH}1": page, ai_search: 429}
    )

    assert failures == ["himalayas:ai: HTTP 429"]
    assert {vacancy.source for vacancy in scout.vacancies().values()} == {"himalayas"}

    scout.boards.answers[ai_search] = page
    scout.run()

    sources = [vacancy.source for vacancy in scout.vacancies().values()]
    assert sources == ["himalayas"] * 2 + ["himalayas:ai"] * 2


def test_a_disabled_aggregator_is_not_polled(scout: Scout) -> None:
    assert collect(scout, HN + "enabled = false\n", {}) == {}


def test_a_failed_aggregator_does_not_stop_the_others(scout: Scout) -> None:
    answers = hn_answers() | {
        REMOTIVE_JOBS: 429,
        f"{HIMALAYAS_SEARCH}1": {"unexpected": True},
    }

    assert poll(scout, REMOTIVE + HN + HIMALAYAS, answers) == [
        "remotive: HTTP 429",
        "himalayas: unexpected answer: KeyError: 'jobs'",
    ]

    assert len(scout.vacancies()) == 4
