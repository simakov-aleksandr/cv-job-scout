"""The `cv-job-scout` command."""

import argparse
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx

from cv_job_scout.evaluator import ClaudeEvaluator, Evaluator
from cv_job_scout.pipeline import run
from cv_job_scout.workspace import (
    Workspace,
    WorkspaceError,
    init_workspace,
    load_workspace,
)

DEFAULT_WORKSPACE = Path("~/cv-job-scout")
# Seconds a source has to answer.
HTTP_TIMEOUT = 30


def main(
    argv: list[str] | None = None,
    *,
    http: httpx.Client | None = None,
    evaluator: Evaluator | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    """Run one command and return the exit code: 0 done, 1 done but something failed on the way, 2 not started."""
    args = build_parser().parse_args(argv)
    if args.command == "init":
        return init_command(args.folder.expanduser().resolve())
    if not args.no_send:
        print(
            "Sending to Telegram is not supported yet: add --no-send to archive the digest only",
            file=sys.stderr,
        )
        return 2
    try:
        workspace = load_workspace(args.workspace.expanduser().resolve())
    except WorkspaceError as error:
        print(error, file=sys.stderr)
        return 2
    with http or httpx.Client(timeout=HTTP_TIMEOUT) as client:
        return run_command(
            workspace, client, evaluator or ClaudeEvaluator(cwd=workspace.folder), now
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cv-job-scout",
        description="Finds new vacancies that fit your resumes and puts the best in a digest.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser(
        "init",
        help="create a workspace: settings, candidate profile, sources and resumes",
    )
    init.add_argument(
        "folder",
        type=Path,
        nargs="?",
        default=DEFAULT_WORKSPACE,
        help=f"default: {DEFAULT_WORKSPACE}",
    )
    run = commands.add_parser(
        "run", help="collect vacancies, evaluate the new ones and write a digest"
    )
    run.add_argument(
        "--workspace", type=Path, default=Path(), help="default: the current folder"
    )
    run.add_argument(
        "--no-send", action="store_true", help="only archive the digest in digests/"
    )
    return parser


def init_command(folder: Path) -> int:
    created = init_workspace(folder)
    print(f"Workspace: {folder}")
    print(
        f"Created: {', '.join(created)}"
        if created
        else "Nothing to create: every file is already there"
    )
    return 0


def run_command(
    workspace: Workspace,
    http: httpx.Client,
    evaluator: Evaluator,
    now: Callable[[], datetime],
) -> int:
    result = run(workspace, http, evaluator, now)
    for failure in result.failures:
        print(f"failed: {failure}", file=sys.stderr)
    print(f"Digest: {result.digest_file}")
    return 1 if result.failures else 0
