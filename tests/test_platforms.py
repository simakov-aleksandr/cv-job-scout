"""What differs between macOS, Linux and Windows. CI runs the tests on all three."""

import importlib
import os
import pkgutil
import subprocess
import sys
from pathlib import Path

import pytest

import cv_job_scout

MODULES = [
    module.name
    for module in pkgutil.walk_packages(cv_job_scout.__path__, "cv_job_scout.")
]


@pytest.mark.parametrize("module", MODULES)
def test_every_module_can_be_imported(module: str) -> None:
    importlib.import_module(module)


def test_output_the_encoding_cannot_hold_does_not_break_a_command(
    tmp_path: Path,
) -> None:
    """Windows gives a redirected output the system's code page, not UTF-8."""
    workspace = tmp_path / "поиск"

    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from cv_job_scout.cli import main; sys.exit(main())",
            "init",
            str(workspace),
        ],
        capture_output=True,
        encoding="cp1252",
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert r"\u043f\u043e\u0438\u0441\u043a" in completed.stdout
    assert (workspace / "profile.toml").is_file()
