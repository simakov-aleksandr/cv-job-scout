"""`sources add` on recorded answers: what it writes to `sources.toml` and what it says."""

from pathlib import Path
from typing import Any

import pytest

from cv_job_scout.cli import main
from cv_job_scout.sources.config import Board, TelegramChannel
from cv_job_scout.workspace import load_workspace
from tests.conftest import FIXTURES, LINEAR_BOARD, SOURCES, Scout
from tests.test_board_adapters import recorded

METABASE_URL = "https://jobs.lever.co/metabase"
METABASE_POSTINGS = "https://api.lever.co/v0/postings/metabase?mode=json"
TYPEFORM_URL = "https://job-boards.greenhouse.io/typeform"
TYPEFORM_JOBS = "https://boards-api.greenhouse.io/v1/boards/typeform/jobs?content=true"
CHANNABLE_VACANCY = "https://jobs.channable.com/o/customer-success-manager-france-5"


def add(scout: Scout, url: str, *options: str) -> int:
    return main(
        ["sources", "add", url, "--workspace", str(scout.folder), *options],
        http=scout.boards.client(),
    )


def sources_file(scout: Scout) -> Path:
    return scout.folder / "sources.toml"


def added(scout: Scout) -> Board:
    """The last board of the workspace, which must be valid as a whole."""
    return load_workspace(scout.folder).sources.board[-1]


def test_a_board_is_probed_and_appended(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    scout.boards.answers = {METABASE_POSTINGS: recorded("lever_metabase.json")}

    assert add(scout, f"{METABASE_URL}/85f454d8-e795-4978-8a2b-4b8bfa7d7c37") == 0

    assert added(scout) == Board(adapter="lever", slug="metabase", company="Metabase")
    assert scout.boards.requested == [METABASE_POSTINGS]
    output = capsys.readouterr().out
    assert "lever:metabase" in output
    assert "3 vacancies" in output


def test_appending_keeps_the_rest_of_the_file_as_it_is(scout: Scout) -> None:
    before = b'# My boards\r\n[[board]] # the best\r\nslug = "linear"\r\nadapter = "ashby"\r\ncompany = "Linear"\r\n\r\n# No newline at the end'
    sources_file(scout).write_bytes(before)
    scout.boards.answers = {METABASE_POSTINGS: recorded("lever_metabase.json")}

    assert add(scout, METABASE_URL) == 0

    assert sources_file(scout).read_bytes().startswith(before)
    boards = load_workspace(scout.folder).sources.board
    assert [board.name for board in boards] == ["ashby:linear", "lever:metabase"]


def test_a_lever_eu_board_is_added_with_its_instance(scout: Scout) -> None:
    scout.boards.answers = {
        "https://api.eu.lever.co/v0/postings/metabase?mode=json": recorded(
            "lever_metabase.json"
        )
    }

    assert add(scout, "https://jobs.eu.lever.co/metabase") == 0

    assert added(scout).eu


def test_the_given_company_is_written_as_it_is(scout: Scout) -> None:
    scout.boards.answers = {TYPEFORM_JOBS: recorded("greenhouse_typeform.json")}
    company = 'Type "form" \\ Größe'

    assert add(scout, TYPEFORM_URL, "--company", company) == 0

    assert added(scout).company == company
    # Nothing but the probe: the name is not asked for.
    assert scout.boards.requested == [TYPEFORM_JOBS]


def rippling_answers() -> dict[str, Any]:
    url = "https://api.rippling.com/platform/api/ats/v1/board/scentbird/jobs"
    jobs = recorded("rippling_scentbird.json")
    details = recorded("rippling_scentbird_22292490.json")
    return {url: jobs} | {f"{url}/{job['uuid']}": details for job in jobs}


@pytest.mark.parametrize(
    ("url", "answers", "company"),
    [
        (
            TYPEFORM_URL,
            {
                TYPEFORM_JOBS: recorded("greenhouse_typeform.json"),
                "https://boards-api.greenhouse.io/v1/boards/typeform": {
                    "name": "Typeform S.L.",
                    "content": "",
                },
            },
            "Typeform S.L.",
        ),
        (
            "https://apply.workable.com/blueground/",
            {
                "https://apply.workable.com/api/v1/widget/accounts/blueground?details=true": recorded(
                    "workable_blueground.json"
                )
                | {"name": "Blueground Inc"}
            },
            "Blueground Inc",
        ),
        (
            "https://mayflower.recruitee.com",
            {
                "https://mayflower.recruitee.com/api/offers/": {
                    "offers": [
                        offer | {"company_name": "Mayflower Ltd"}
                        for offer in recorded("recruitee_mayflower.json")["offers"]
                    ]
                }
            },
            "Mayflower Ltd",
        ),
        (
            "https://careers.sumsub.com/jobs",
            {
                "https://careers.sumsub.com/jobs.rss": recorded(
                    "teamtailor_sumsub.rss"
                ).replace("<title>Sumsub</title>", "<title>Sum&amp;Sub</title>")
            },
            "Sum&Sub",
        ),
        (
            "https://ats.rippling.com/scentbird/jobs",
            rippling_answers(),
            "Scentbird Inc",
        ),
        # The board's API does not name the company.
        (
            "https://jobs.gem.com/bikky",
            {
                "https://api.gem.com/job_board/v0/bikky/job_posts/": recorded(
                    "gem_bikky.json"
                )
            },
            "Bikky",
        ),
        (
            "https://vivid.jobs.personio.de",
            {
                "https://vivid.jobs.personio.de/xml?language=en": recorded(
                    "personio_vivid.xml"
                )
            },
            "Vivid",
        ),
        # A slug with capitals is kept as the company spells it.
        (
            "https://jobs.lever.co/AIFund",
            {
                "https://api.lever.co/v0/postings/AIFund?mode=json": recorded(
                    "lever_metabase.json"
                )
            },
            "AIFund",
        ),
        # The name is not worth failing for.
        (
            TYPEFORM_URL,
            {TYPEFORM_JOBS: recorded("greenhouse_typeform.json")},
            "Typeform",
        ),
    ],
)
def test_the_company_is_named_by_its_board_or_else_by_the_slug(
    scout: Scout, url: str, answers: dict[str, Any], company: str
) -> None:
    scout.boards.answers = answers

    assert add(scout, url) == 0

    assert added(scout).company == company


def test_bamboohr_and_breezy_name_the_company(scout: Scout) -> None:
    readymag = "https://readymag.bamboohr.com/careers"
    opening = recorded("bamboohr_readymag.json")["result"][0]
    sdg = "https://social-discovery-ventures.breezy.hr"
    job = recorded("breezy_social-discovery-ventures.json")[0]
    scout.boards.answers = {
        f"{readymag}/list": {"result": [opening]},
        f"{readymag}/{opening['id']}/detail": recorded("bamboohr_readymag_82.json"),
        f"{readymag}/company-info": {"result": {"name": "Readymag Inc"}},
        f"{sdg}/json": [job],
        job["url"]: recorded("breezy_social-discovery-ventures_183cf3db.html"),
    }

    assert add(scout, readymag) == 0
    assert added(scout).company == "Readymag Inc"

    assert add(scout, sdg) == 0
    assert added(scout).company == "Social Discovery Group"


@pytest.mark.parametrize(
    ("answer", "reason"), [(404, "HTTP 404"), ([], "no vacancies")]
)
def test_a_board_that_does_not_answer_or_is_empty_is_added_only_by_force(
    scout: Scout, capsys: pytest.CaptureFixture[str], answer: Any, reason: str
) -> None:
    scout.boards.answers = {METABASE_POSTINGS: answer}

    assert add(scout, METABASE_URL) == 1

    error = capsys.readouterr().err
    assert f"lever:metabase: {reason}" in error
    assert "--force" in error
    assert sources_file(scout).read_text(encoding="utf-8") == SOURCES

    assert add(scout, METABASE_URL, "--force") == 0

    assert added(scout).name == "lever:metabase"
    assert reason in capsys.readouterr().out


@pytest.mark.parametrize("enabled", ["true", "false"])
def test_a_board_already_present_is_not_added_again(
    scout: Scout, capsys: pytest.CaptureFixture[str], enabled: str
) -> None:
    path = sources_file(scout)
    metabase = f'\n[[board]]\nadapter = "lever"\nslug = "Metabase"\ncompany = "M"\nenabled = {enabled}\n'
    path.write_text(SOURCES + metabase, encoding="utf-8")

    assert add(scout, METABASE_URL, "--force") == 0

    assert path.read_text(encoding="utf-8") == SOURCES + metabase
    output = capsys.readouterr().out
    # SOURCES is a blank line and a table of four lines.
    assert f"{path}:7" in output
    assert ("disabled" in output) == (enabled == "false")
    assert scout.boards.requested == []


def test_a_recruitee_site_on_its_own_domain_is_added_by_its_slug(scout: Scout) -> None:
    answer = recorded("recruitee_channable.json")
    # The recorded offers are without it.
    answer["offers"][0]["mailbox_email"] = "job.aol2k@channable.recruitee.com"
    scout.boards.answers = {
        "https://jobs.channable.com/api/offers/": answer,
        "https://channable.recruitee.com/api/offers/": answer,
    }

    assert add(scout, CHANNABLE_VACANCY) == 0

    assert added(scout).name == "recruitee:channable"


def test_a_site_on_its_own_domain_that_is_no_board_is_not_added_even_by_force(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    assert add(scout, CHANNABLE_VACANCY, "--force") == 1

    error = capsys.readouterr().err
    assert "jobs.channable.com: HTTP 404" in error
    assert "sources-pending.md" in error
    assert sources_file(scout).read_text(encoding="utf-8") == SOURCES


@pytest.mark.parametrize("options", [[], ["--force"]])
def test_a_site_that_only_looks_like_teamtailor_is_suggested_as_pending(
    scout: Scout, capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    assert add(scout, "https://acme.com/jobs", *options) == 1

    error = capsys.readouterr().err
    assert "sources-pending.md" in error
    assert "--force" not in error
    assert sources_file(scout).read_text(encoding="utf-8") == SOURCES


def test_an_empty_teamtailor_site_on_its_own_domain_is_added_by_force(
    scout: Scout,
) -> None:
    scout.boards.answers = {
        "https://careers.acme.com/jobs.rss": "<rss><channel><title>Acme Inc</title></channel></rss>"
    }

    assert add(scout, "https://careers.acme.com/jobs") == 1
    assert add(scout, "https://careers.acme.com/jobs", "--force") == 0

    assert added(scout).company == "Acme Inc"


def test_a_slug_on_lever_s_other_instance_is_not_taken_for_the_same_board(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    text = '[[board]]\nadapter = "lever"\nslug = "metabase"\ncompany = "M"\n'
    sources_file(scout).write_text(text, encoding="utf-8")

    assert add(scout, "https://jobs.eu.lever.co/metabase") == 1

    assert "other Lever instance" in capsys.readouterr().err
    assert sources_file(scout).read_text(encoding="utf-8") == text


def test_an_unrecognized_url_is_an_error_that_suggests_pending(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    assert add(scout, "https://acme.com/careers", "--force") == 1

    error = capsys.readouterr().err
    assert "https://acme.com/careers" in error
    assert "sources-pending.md" in error
    assert scout.boards.requested == []
    assert sources_file(scout).read_text(encoding="utf-8") == SOURCES


def test_sources_are_added_before_the_profile_is_complete(scout: Scout) -> None:
    (scout.folder / "profile.toml").write_text("", encoding="utf-8")
    scout.boards.answers = {METABASE_POSTINGS: recorded("lever_metabase.json")}

    assert add(scout, METABASE_URL) == 0

    assert "metabase" in sources_file(scout).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("[[board]]\n", "sources.toml: board.0.adapter: "),
        # A table cannot be appended to an inline array.
        ("board = []\n", "sources.toml: "),
    ],
)
def test_a_file_that_cannot_take_the_board_is_left_alone(
    scout: Scout, capsys: pytest.CaptureFixture[str], text: str, problem: str
) -> None:
    sources_file(scout).write_text(text, encoding="utf-8")
    scout.boards.answers = {METABASE_POSTINGS: recorded("lever_metabase.json")}

    assert add(scout, METABASE_URL) == 2

    assert problem in capsys.readouterr().err
    assert sources_file(scout).read_text(encoding="utf-8") == text


def test_a_folder_that_is_not_a_workspace_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["sources", "add", METABASE_URL, "--workspace", str(tmp_path)]) == 2

    assert "is not a workspace" in capsys.readouterr().err


def test_an_empty_company_is_refused(scout: Scout) -> None:
    with pytest.raises(SystemExit):
        add(scout, METABASE_URL, "--company", " ")


def test_ashby_boards_are_the_same_in_any_case(
    scout: Scout, ashby_linear: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    scout.boards.answers = {LINEAR_BOARD: ashby_linear}

    assert add(scout, "https://jobs.ashbyhq.com/Linear") == 0

    assert "already" in capsys.readouterr().out


CHANNEL_PREVIEW = "https://t.me/s/dev_connectablejobs"


@pytest.mark.parametrize(
    "url",
    [
        "https://t.me/dev_connectablejobs",
        "t.me/s/dev_connectablejobs",
        "https://t.me/dev_connectablejobs/2415?single",
    ],
)
def test_a_telegram_channel_is_probed_and_appended(
    scout: Scout, capsys: pytest.CaptureFixture[str], url: str
) -> None:
    preview = (FIXTURES / "telegram_preview.html").read_text(encoding="utf-8")
    scout.boards.answers = {CHANNEL_PREVIEW: preview}

    assert add(scout, url) == 0

    sources = load_workspace(scout.folder).sources
    assert sources.telegram == [TelegramChannel(channel="dev_connectablejobs")]
    assert [board.name for board in sources.board] == ["ashby:linear"]
    assert "telegram:dev_connectablejobs, 20 posts" in capsys.readouterr().out

    assert add(scout, "https://t.me/Dev_ConnectableJobs") == 0

    assert f"already there: {sources_file(scout)}:7" in capsys.readouterr().out
    assert load_workspace(scout.folder).sources == sources


def test_a_channel_that_does_not_answer_is_added_only_by_force(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    assert add(scout, "https://t.me/dev_connectablejobs") == 1

    error = capsys.readouterr().err
    assert "telegram:dev_connectablejobs: HTTP 404" in error
    assert "--force" in error
    assert sources_file(scout).read_text(encoding="utf-8") == SOURCES

    assert add(scout, "https://t.me/dev_connectablejobs", "--force") == 0

    assert len(load_workspace(scout.folder).sources.telegram) == 1


@pytest.mark.parametrize(
    ("url", "options", "problem"),
    [
        ("https://t.me/+qjuoSC5xsotlNjEy", [], "public channel"),
        ("https://t.me/joinchat/AAAAAE", [], "public channel"),
        ("https://t.me/c/1234567890/12", [], "public channel"),
        ("https://t.me/dev_connectablejobs", ["--company", "A"], "--company"),
    ],
)
def test_what_is_not_a_public_channel_is_not_added(
    scout: Scout,
    capsys: pytest.CaptureFixture[str],
    url: str,
    options: list[str],
    problem: str,
) -> None:
    assert add(scout, url, *options) == 1

    assert problem in capsys.readouterr().err
    assert scout.boards.requested == []
    assert sources_file(scout).read_text(encoding="utf-8") == SOURCES
