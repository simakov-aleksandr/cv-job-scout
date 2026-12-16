import tomllib
from pathlib import Path

import pytest

from cv_job_scout.cli import main
from tests.conftest import LINEAR_BOARD, SOURCES, Scout


def run_command(scout: Scout, *options: str) -> int:
    return main(
        ["run", "--workspace", str(scout.folder), *options],
        http=scout.boards.client(),
        evaluator=scout.evaluator,
        now=scout.clock,
    )


def test_run_prints_where_the_digest_is(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_command(scout, "--no-send") == 0

    [digest] = (scout.folder / "digests").iterdir()
    output = capsys.readouterr()
    assert str(digest) in output.out
    assert output.err == ""


def test_run_reports_what_failed_and_still_archives_the_digest(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    scout.boards.answers[LINEAR_BOARD] = 404

    assert run_command(scout, "--no-send") == 1

    output = capsys.readouterr()
    assert "ashby:linear: HTTP 404" in output.err
    assert len(list((scout.folder / "digests").iterdir())) == 1


def test_run_without_telegram_secrets_refuses_before_doing_anything(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    (scout.folder / ".env").unlink()

    assert run_command(scout) == 2

    assert "missing TELEGRAM_BOT_TOKEN" in capsys.readouterr().err
    assert not (scout.folder / "data").exists()


def test_run_with_no_send_needs_no_telegram_secrets(scout: Scout) -> None:
    (scout.folder / ".env").unlink()

    assert run_command(scout, "--no-send") == 0

    assert scout.telegram.payloads == []


def test_run_finds_the_workspace_in_the_current_folder(
    scout: Scout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(scout.folder)

    assert (
        main(
            ["run", "--no-send"],
            http=scout.boards.client(),
            evaluator=scout.evaluator,
            now=scout.clock,
        )
        == 0
    )

    assert len(scout.runs()) == 1


def test_run_names_a_resume_file_that_is_missing_and_a_misspelled_field(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    (scout.folder / "resumes" / "ai-en.md").unlink()
    (scout.folder / "cv-job-scout.toml").write_text("batchsize = 5\n", encoding="utf-8")

    assert run_command(scout, "--no-send") == 2

    error = capsys.readouterr().err
    assert "profile.toml: resumes.1.file: " in error
    assert "cv-job-scout.toml: batchsize: " in error


def test_run_names_a_board_or_a_resume_listed_twice(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("sources.toml", "profile.toml"):
        path = scout.folder / name
        text = path.read_text(encoding="utf-8").replace('"ai-en"', '"fullstack-en"')
        path.write_text(text + SOURCES * (name == "sources.toml"), encoding="utf-8")

    assert run_command(scout, "--no-send") == 2

    error = capsys.readouterr().err
    assert "sources.toml: board: listed more than once: ashby:linear" in error
    assert "profile.toml: resumes: listed more than once: fullstack-en" in error


def test_version_is_the_installed_package_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    pyproject = Path(__file__).parent.parent / "pyproject.toml"
    declared = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]

    with pytest.raises(SystemExit) as stopped:
        main(["--version"])

    assert stopped.value.code == 0
    assert capsys.readouterr().out == f"cv-job-scout {declared['version']}\n"
