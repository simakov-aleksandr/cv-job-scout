"""`validate` and the same checks when `run` starts."""

from collections.abc import Callable
from pathlib import Path

import pytest

from cv_job_scout.cli import main
from tests.conftest import Scout
from tests.test_aggregators import HIMALAYAS, HN
from tests.test_cli import run_command


def validate(folder: Path) -> int:
    return main(["validate", "--workspace", str(folder)])


def edit(name: str, old: str, new: str) -> Callable[[Path], None]:
    def change(folder: Path) -> None:
        text = (folder / name).read_text(encoding="utf-8")
        assert old in text
        (folder / name).write_text(text.replace(old, new), encoding="utf-8")

    return change


def condition(line: str) -> Callable[[Path], None]:
    return edit("profile.toml", "max_age_days = 7", f"max_age_days = 7\n{line}")


def reason_id(old: str, new: str) -> Callable[[Path], None]:
    return edit("profile.toml", f'id = "{old}"', f'id = "{new}"')


def schedule_times(times: str) -> Callable[[Path], None]:
    def change(folder: Path) -> None:
        (folder / "cv-job-scout.toml").write_text(f"[schedule]\ntimes = [{times}]\n")

    return change


def test_validate_accepts_a_complete_workspace(
    scout: Scout, capsys: pytest.CaptureFixture[str]
) -> None:
    condition(
        'min_salary = 3000\ncurrency = "EUR"\nperiod = "month"\ncurrency_margin = 0.1\n'
        'title_stop_words = ["Lead"]\ntitle_stop_stack = ["Java"]\ntitle_wanted_stack = ["React"]\n'
        'company_stop_words = ["Recruitment"]\nworkplace_types = ["remote", "hybrid"]\n'
        "[currency_rates]\nUSD = 0.9"
    )(scout.folder)

    assert validate(scout.folder) == 0

    output = capsys.readouterr()
    assert str(scout.folder) in output.out
    assert output.err == ""


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (
            lambda folder: (folder / "resumes" / "ai-en.md").unlink(),
            "profile.toml: resumes.1.file: ",
        ),
        (
            reason_id("unwanted_domain", "requires_relocation"),
            "profile.toml: rejection_reasons: listed more than once: requires_relocation",
        ),
        (
            reason_id("unwanted_domain", "other"),
            "profile.toml: rejection_reasons: built in, must not be declared: other",
        ),
        (
            reason_id("unwanted_domain", "not_vacancy"),
            "profile.toml: rejection_reasons: built in, must not be declared: not_vacancy",
        ),
        (
            condition('workplace_types = ["remote", "office"]'),
            "profile.toml: hard_conditions.workplace_types.1: Input should be 'remote', 'hybrid' or 'onsite'",
        ),
        (
            condition("min_salary = 3000"),
            "profile.toml: hard_conditions: min_salary, currency and period go together, missing: currency, period",
        ),
        (
            condition('title_stop_words = [" "]'),
            "profile.toml: hard_conditions.title_stop_words.0: ",
        ),
        (
            condition("[currency_rates]\nUSD = 0"),
            "profile.toml: currency_rates.USD: ",
        ),
        (
            edit("sources.toml", '"ashby"', '"ashbi"'),
            "sources.toml: board.0.adapter: ",
        ),
        (
            edit("sources.toml", "[[board]]", "[[board]]\neu = true"),
            "sources.toml: board.0: eu is only for lever boards",
        ),
        (
            edit("sources.toml", "[[board]]", '[[board]]\nfrequency = "weekly"'),
            "sources.toml: board.0.frequency: ",
        ),
        (
            edit("sources.toml", "[[board]]", f"{HIMALAYAS * 2}[[board]]"),
            "sources.toml: aggregator: listed more than once: himalayas",
        ),
        (
            edit("sources.toml", "[[board]]", f"{HN}params.q = 'ai'\n[[board]]"),
            "sources.toml: aggregator.0: hn takes no params",
        ),
        (
            lambda folder: (folder / "cv-job-scout.toml").write_text("batch_size = 0"),
            "cv-job-scout.toml: batch_size: ",
        ),
        (
            schedule_times('"9:00"'),
            "cv-job-scout.toml: schedule.times.0: must be HH:MM, from 00:00 to 23:59",
        ),
        (
            schedule_times('"09:00", "09:00"'),
            "cv-job-scout.toml: schedule.times: listed more than once: 09:00",
        ),
        (
            schedule_times(""),
            "cv-job-scout.toml: schedule.times: ",
        ),
    ],
)
def test_validate_names_the_file_and_the_field_and_run_refuses_with_the_same_words(
    scout: Scout,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[Path], None],
    problem: str,
) -> None:
    change(scout.folder)

    assert validate(scout.folder) == 1
    message = capsys.readouterr().err
    assert message.startswith(problem)
    assert message.count("\n") == 1

    assert run_command(scout, "--no-send") == 2
    assert message in capsys.readouterr().err
    assert not (scout.folder / "data").exists()


def test_validate_outside_a_workspace_points_to_init(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert validate(tmp_path) == 1

    assert "cv-job-scout init" in capsys.readouterr().err
