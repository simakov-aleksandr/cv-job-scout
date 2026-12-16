"""Which board a URL points to."""

import pytest

from cv_job_scout.sources.board_links import BoardLink, RecruiteeSite, board_link

ASHBY = BoardLink("ashby", "linear")
GREENHOUSE = BoardLink("greenhouse", "typeform")
JETBRAINS = BoardLink("greenhouse", "jetbrains")
LEVER = BoardLink("lever", "metabase")
WORKABLE = BoardLink("workable", "blueground")
RECRUITEE = BoardLink("recruitee", "mayflower")
SUMSUB = BoardLink("teamtailor", "careers.sumsub.com")
INSENSE = BoardLink("teamtailor", "insense.na.teamtailor.com")
PERSONIO = BoardLink("personio", "vivid")
RIPPLING = BoardLink("rippling", "scentbird")
FRESHTEAM = BoardLink("freshteam", "fieldmaterials")
BAMBOOHR = BoardLink("bamboohr", "readymag")
BREEZY = BoardLink("breezy", "social-discovery-ventures")
GEM = BoardLink("gem", "bikky")


@pytest.mark.parametrize(
    ("url", "link"),
    [
        ("https://jobs.ashbyhq.com/linear", ASHBY),
        ("https://jobs.ashbyhq.com/Linear/?utm_source=x", ASHBY),
        (
            "https://jobs.ashbyhq.com/linear/069c4628-88d7-4e4d-b393-c996fc7f3076/application",
            ASHBY,
        ),
        ("https://job-boards.greenhouse.io/typeform", GREENHOUSE),
        (
            "https://job-boards.greenhouse.io/typeform/jobs/7942504?gh_src=tg",
            GREENHOUSE,
        ),
        ("https://boards.greenhouse.io/typeform/jobs/7942504", GREENHOUSE),
        ("https://boards.greenhouse.io/embed/job_board?for=typeform", GREENHOUSE),
        (
            "https://job-boards.greenhouse.io/embed/job_app?for=typeform&token=7942504",
            GREENHOUSE,
        ),
        ("https://job-boards.eu.greenhouse.io/jetbrains", JETBRAINS),
        ("https://job-boards.eu.greenhouse.io/jetbrains/jobs/4512345007", JETBRAINS),
        ("https://jobs.lever.co/metabase", LEVER),
        (
            "https://jobs.lever.co/metabase/85f454d8-e795-4978-8a2b-4b8bfa7d7c37/apply",
            LEVER,
        ),
        # Lever tells the case of a slug apart: "aifund" is a 404.
        ("https://jobs.lever.co/AIFund", BoardLink("lever", "AIFund")),
        ("https://jobs.eu.lever.co/acme", BoardLink("lever", "acme", eu=True)),
        (
            "https://jobs.eu.lever.co/acme/85f454d8-e795-4978-8a2b-4b8bfa7d7c37",
            BoardLink("lever", "acme", eu=True),
        ),
        ("https://apply.workable.com/blueground/", WORKABLE),
        # Workable's API has slugs in lower case only.
        ("https://apply.workable.com/Blueground/j/407973D643/apply/", WORKABLE),
        ("https://mayflower.recruitee.com/", RECRUITEE),
        ("https://mayflower.recruitee.com/o/content-specialist/c/new", RECRUITEE),
        (
            "https://jobs.channable.com/o/customer-success-manager-france-5",
            RecruiteeSite("jobs.channable.com"),
        ),
        (
            "https://jobs.channable.com/l/en/o/open-application",
            RecruiteeSite("jobs.channable.com"),
        ),
        ("https://insense.na.teamtailor.com", INSENSE),
        ("https://insense.na.teamtailor.com/jobs/123-designer", INSENSE),
        ("https://careers.sumsub.com/jobs", SUMSUB),
        ("https://careers.sumsub.com/en/jobs", SUMSUB),
        ("https://careers.sumsub.com/jobs/8626624-solutions-engineer-emea", SUMSUB),
        (
            "https://careers.sumsub.com/jobs/8626624-solutions-engineer-emea/applications/new",
            SUMSUB,
        ),
        ("https://vivid.jobs.personio.de/job/2425174?language=en", PERSONIO),
        ("https://vivid.jobs.personio.com/", PERSONIO),
        ("https://ats.rippling.com/scentbird/jobs", RIPPLING),
        (
            "https://ats.rippling.com/en-GB/scentbird/jobs/40a18511-0ec0-4804-af51-846fd6b85e73",
            RIPPLING,
        ),
        ("https://fieldmaterials.freshteam.com/jobs", FRESHTEAM),
        ("https://fieldmaterials.freshteam.com/jobs/WajZYflke_97/engineer", FRESHTEAM),
        ("https://readymag.bamboohr.com/careers/82", BAMBOOHR),
        ("https://social-discovery-ventures.breezy.hr/", BREEZY),
        (
            "https://social-discovery-ventures.breezy.hr/p/183cf3db914901-chief-executive-officer-dil-mil",
            BREEZY,
        ),
        ("https://jobs.gem.com/bikky", GEM),
        ("https://jobs.gem.com/bikky/am9icG9zdDrP5IqcZu0IhY1Emnex5eON", GEM),
        (
            "https://jobs.ashbyhq.com/Social%20Discovery/",
            BoardLink("ashby", "social discovery"),
        ),
        # As people copy them.
        ("  jobs.lever.co/metabase  ", LEVER),
        ("HTTPS://Jobs.Lever.co/metabase#openings", LEVER),
    ],
)
def test_a_board_is_recognized(url: str, link: BoardLink | RecruiteeSite) -> None:
    assert board_link(url) == link


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not a link",
        "https://",
        "https://[broken",
        "https://acme.com",
        "https://acme.com/careers",
        "https://acme.com/careers?gh_jid=123",
        "https://acme.com/jobs/senior-engineer",
        "mailto:jobs@acme.com",
        "https://notlever.co/acme",
        "https://jobs.lever.co.evil.com/acme",
        "https://jobs.lever.co/a%2Fb",
        # The ATS's own sites, and links that do not say whose board it is.
        "https://jobs.lever.co/",
        "https://jobs.ashbyhq.com",
        "https://www.bamboohr.com/careers/",
        "https://app.breezy.hr/p/123",
        "https://www.teamtailor.com/jobs",
        "https://apply.workable.com/j/407973D643",
        "https://boards.greenhouse.io/embed/job_board",
    ],
)
def test_any_other_url_is_not_a_board(url: str) -> None:
    assert board_link(url) is None
