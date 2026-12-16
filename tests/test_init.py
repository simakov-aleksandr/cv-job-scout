import re
import tomllib
from pathlib import Path

import pytest

from cv_job_scout.cli import main


def test_init_creates_a_workspace_with_commented_templates(tmp_path: Path) -> None:
    folder = tmp_path / "search"

    assert main(["init", str(folder)]) == 0

    assert sorted(path.name for path in folder.iterdir()) == [
        "cv-job-scout.toml",
        "profile.toml",
        "resumes",
        "sources.toml",
    ]
    assert (folder / "resumes").is_dir()
    for name in ("cv-job-scout.toml", "profile.toml", "sources.toml"):
        text = (folder / name).read_text(encoding="utf-8")
        assert "# " in text
        tomllib.loads(text)


def test_init_enables_the_aggregators_without_a_country_filter(tmp_path: Path) -> None:
    main(["init", str(tmp_path)])

    sources = tomllib.loads((tmp_path / "sources.toml").read_text(encoding="utf-8"))

    assert sources == {
        "aggregator": [
            {"adapter": "hn"},
            {"adapter": "remotive", "params": {"category": "software-dev"}},
            {
                "adapter": "himalayas",
                "params": {"q": "software engineer", "sort": "recent"},
            },
        ]
    }


def test_init_keeps_the_files_a_workspace_already_has(tmp_path: Path) -> None:
    (tmp_path / "profile.toml").write_text("# mine\n", encoding="utf-8")

    assert main(["init", str(tmp_path)]) == 0

    assert (tmp_path / "profile.toml").read_text(encoding="utf-8") == "# mine\n"
    assert (tmp_path / "sources.toml").exists()


def test_run_outside_a_workspace_points_to_init(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", "--no-send", "--workspace", str(tmp_path)]) == 2

    assert "cv-job-scout init" in capsys.readouterr().err


def test_run_on_a_fresh_workspace_names_what_is_left_to_fill_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["init", str(tmp_path)])

    assert main(["run", "--no-send", "--workspace", str(tmp_path)]) == 2

    error = capsys.readouterr().err
    assert "profile.toml: candidate" in error
    assert "profile.toml: resumes" in error


def test_the_template_is_a_valid_workspace_once_its_examples_are_uncommented(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["init", str(tmp_path)])
    (tmp_path / "resumes" / "fullstack-en.md").write_text("# Me\n", encoding="utf-8")
    for name in ("profile.toml", "sources.toml"):
        path = tmp_path / name
        uncommented = re.sub(
            r"^# (?=\[|\w+ = )",
            "",
            path.read_text(encoding="utf-8"),
            flags=re.MULTILINE,
        )
        path.write_text(uncommented, encoding="utf-8")

    assert main(["validate", "--workspace", str(tmp_path)]) == 0, capsys.readouterr()
