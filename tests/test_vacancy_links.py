"""Which links of a post are vacancies, and which link texts name a role. Most are from real posts."""

import pytest

from cv_job_scout.sources.vacancy_links import BoardVacancy, named_role, vacancy_link

YAZIO = "18b9bbcd-3731-44ce-92b4-169396fca380"


@pytest.mark.parametrize(
    ("url", "board"),
    [
        (
            f"https://jobs.ashbyhq.com/yazio/{YAZIO}",
            BoardVacancy("ashby", "yazio", YAZIO),
        ),
        (
            f"https://jobs.ashbyhq.com/Yazio/{YAZIO.upper()}/application?utm_source=tg",
            BoardVacancy("ashby", "yazio", YAZIO),
        ),
        (
            "https://job-boards.greenhouse.io/wooga/jobs/8213462",
            BoardVacancy("greenhouse", "wooga", "8213462"),
        ),
        (
            "https://job-boards.eu.greenhouse.io/jetbrains/jobs/4975244101?gh_src=tg",
            BoardVacancy("greenhouse", "jetbrains", "4975244101"),
        ),
        (
            "https://boards.greenhouse.io/embed/job_app?for=wooga&token=8213462",
            BoardVacancy("greenhouse", "wooga", "8213462"),
        ),
        (
            f"https://jobs.lever.co/AIFund/{YAZIO}/apply",
            BoardVacancy("lever", "AIFund", YAZIO),
        ),
        (
            f"https://jobs.eu.lever.co/pnlfin/{YAZIO}",
            BoardVacancy("lever", "pnlfin", YAZIO, eu=True),
        ),
        (
            "https://apply.workable.com/fpmarkets/j/35acfd5bc9/",
            BoardVacancy("workable", "fpmarkets", "35ACFD5BC9"),
        ),
    ],
)
def test_a_vacancy_on_a_board_that_is_read_by_link(
    url: str, board: BoardVacancy
) -> None:
    link = vacancy_link(url)

    assert link is not None
    assert link.board == board


@pytest.mark.parametrize(
    "url",
    [
        "https://careers.wolt.com/en/jobs/1/8074534",
        "https://careers.tangem.com/senior-android-developer",
        "https://www.mu.se/positions/position-ff_27a",
        "https://www.lexsy.ai/careers/role-brief/senior-ai-engineer",
        "https://www.emergingtravel.com/career/positions/103/",
        "https://medvidi.com/careers/co/spain/DC.17A-83.601/senior-frontend-developer/all",
        "https://www.linkedin.com/jobs/view/backend-developer-armenia-at-yango-4476171904/",
        "https://tabby.pinpointhq.com/en/postings/38f0fe8f-f9fd-42c6-bcfb-1213939b2cab",
        "https://acme.com/careers?gh_jid=4512345",
        # Boards of the adapters that do not read by link.
        "https://stellartech.bamboohr.com/careers/271",
        "https://mayflower.recruitee.com/o/senior-developer",
        "https://acme.breezy.hr/p/183cf3db-senior-developer",
        "https://vivid.jobs.personio.de/job/1234567",
        "https://ats.rippling.com/scentbird/jobs/22292490-1111-2222-3333-444455556666",
        "https://jobs.gem.com/bikky/am9icG9zdDq",
        # Without the board's slug there is no asking its API.
        "https://apply.workable.com/j/407973D643",
        "https://acme.com/jobs/123-backend-engineer?location=Berlin",
    ],
)
def test_a_vacancy_s_page_elsewhere(url: str) -> None:
    link = vacancy_link(url)

    assert link is not None
    assert link.board is None


@pytest.mark.parametrize(
    "url",
    [
        # Roots of boards and careers sites.
        "https://jobs.ashbyhq.com/peec/",
        "https://job-boards.greenhouse.io/jetbrains",
        "https://jobs.eu.lever.co/pnlfin",
        "https://apply.workable.com/cloudlinux-1/",
        "https://jobs.gem.com/bikky",
        "https://ats.rippling.com/scentbird/jobs",
        "https://mayflower.recruitee.com/",
        "https://sweatcoin.teamtailor.com/jobs/",
        "https://careers.wolt.com/en",
        "https://mu.se/positions",
        "https://fundraiseup.com/careers/#careers-jobs-list-table",
        # Filtered listings.
        "https://jobs.lever.co/1inch/?location=Portugal",
        "https://careers.olxgroup.com/jobs/?locations=pt",
        "https://careers.devexperts.com/vacancies/?country=pt",
        "https://career.luxoft.com/jobs?keyword=&amp;country[]=Portugal",
        "https://careers.glovoapp.com/jobs-at-glovo/?countries%5B%5D=Portugal&amp;cities%5B%5D=Lisbon",
        "https://www.comeet.com/jobs/tripleten/98.008?location=Portugal",
        "https://jobs.workable.com/company/bkjsnJhFtKxFdC42nYHJSZ/jobs-at-joom?location=Portugal",
        "https://www.linkedin.com/jobs/search-results/?currentJobId=4453201956&amp;keywords=jobs",
        # News and the company's own site.
        "https://techcrunch.com/2025/11/17/peec-ai-raises-21m-to-help-brands-adapt/",
        "https://www.mu.se/post/muse-group-rebrand",
        "https://medvidi.com/about-us/",
        "https://www.lexsy.ai/",
        # People, posts and channels, one of them called "jobs".
        "https://www.linkedin.com/in/artyom-smirnov/?originalSubdomain=cy",
        "https://t.me/dev_connectablejobs/2386",
        "https://t.me/jobs/512",
        "https://telegram.me/jobs/512",
        # No web pages.
        "mailto:jobs@acme.com",
        "tg://resolve?domain=jobs",
        "https://[broken/jobs/1",
    ],
)
def test_a_link_that_is_no_vacancy(url: str) -> None:
    assert vacancy_link(url) is None


@pytest.mark.parametrize(
    ("text", "role"),
    [
        ("Senior Data Scientist", "Senior Data Scientist"),
        ("  Senior\nNode.js Engineer ", "Senior Node.js Engineer"),
        ("here", None),
        ("👉 Apply here", None),
        ("Apply", None),
        ("Job description", None),
        ("тут", None),
        ("Узнать подробнее: тут", None),
        ("", None),
        ("🤝", None),
        ("Ashby", None),
        ("https://jobs.ashbyhq.com/peec/x", None),
        ("jobs.ashbyhq.com/peec/123", None),
        ("Peec AI", None),
        ("peec", None),
    ],
)
def test_which_link_texts_name_the_role(text: str, role: str | None) -> None:
    assert named_role(text, company="peec") == role


def test_a_link_carries_the_role_its_text_names() -> None:
    url = f"https://jobs.ashbyhq.com/yazio/{YAZIO}"

    named, unnamed = vacancy_link(url, "Data Engineer"), vacancy_link(url, "Yazio")

    assert named is not None
    assert named.title == "Data Engineer"
    assert unnamed is not None
    assert unnamed.title is None


@pytest.mark.parametrize(
    "url",
    [
        "https://www.acme.com/careers/backend?utm_source=tg&gh_src=x",
        "http://acme.com/careers/backend/",
        "https://ACME.com/careers/backend/apply",
    ],
)
def test_links_to_one_page_have_one_key(url: str) -> None:
    link = vacancy_link(url)

    assert link is not None
    assert link.page_key == "acme.com/careers/backend"


def test_a_parameter_that_may_name_the_vacancy_stays_in_the_key() -> None:
    first, second = (
        vacancy_link(f"https://careers.acme.com/job-details?ref=REQ-{number}")
        for number in (1, 2)
    )

    assert first is not None
    assert second is not None
    assert first.page_key != second.page_key
