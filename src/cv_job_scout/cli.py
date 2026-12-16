"""The `cv-job-scout` command."""

import argparse
import io
import sys
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path

import httpx

from cv_job_scout.evaluator import ClaudeEvaluator, Evaluator
from cv_job_scout.lock import RunInProgressError
from cv_job_scout.metrics import render_stats
from cv_job_scout.pipeline import run
from cv_job_scout.rescore import rescore
from cv_job_scout.schedule import (
    Machine,
    ScheduleError,
    scheduler,
    this_machine,
    unreachable_folder_warning,
)
from cv_job_scout.sources.adding import NotAddedError, add_source
from cv_job_scout.store import open_store
from cv_job_scout.telegram import (
    MissingSecretsError,
    TelegramBot,
    TelegramError,
    escape,
    load_secrets,
)
from cv_job_scout.workspace import (
    DB_FILE,
    ENV_FILE,
    LOG_FILE,
    WorkspaceError,
    check_is_workspace,
    init_workspace,
    load_workspace,
)

# Runs `stats` shows unless told otherwise.
DEFAULT_STATS_RUNS = 10
DEFAULT_WORKSPACE = Path("~/cv-job-scout")
# Seconds a source or Telegram has to answer.
HTTP_TIMEOUT = 30
# Most characters of the reason in a failure message: the log has the rest.
FAILURE_MESSAGE_LENGTH = 500
# The furthest `rescore` looks back: a century, so that the date it starts from exists.
MAX_RESCORE_DAYS = 36_500


def main(
    argv: list[str] | None = None,
    *,
    http: httpx.Client | None = None,
    evaluator: Evaluator | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    machine: Machine | None = None,
) -> int:
    """Run one command and return the exit code: 0 done, 1 something failed on the way or `validate` found problems,
    2 not started.
    """
    escape_unprintable_output()
    args = build_parser().parse_args(argv)
    machine = machine or this_machine()
    if args.command == "init":
        return init_command(args.folder.expanduser().resolve(), machine)
    folder = args.workspace.expanduser().resolve()
    if args.command == "validate":
        return validate_command(folder)
    if args.command == "rescore":
        return rescore_command(folder, args.days, now())
    if args.command == "stats":
        return stats_command(folder, args.runs)
    if args.command == "schedule":
        return schedule_command(folder, machine, args.action)
    with http or httpx.Client(timeout=HTTP_TIMEOUT) as client:
        if args.command == "telegram":
            return telegram_test_command(folder, client)
        if args.command == "sources":
            return sources_add_command(
                folder, client, args.url, args.company, force=args.force
            )
        return run_command(
            folder,
            client,
            evaluator or ClaudeEvaluator(cwd=folder),
            now,
            send=not args.no_send,
        )


def escape_unprintable_output() -> None:
    """Let no command fail over a character that the output's encoding lacks, as a redirected one on Windows may.

    stderr already escapes such characters by itself.
    """
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cv-job-scout",
        description="Finds new vacancies that fit your resumes and puts the best in a digest.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version('cv-job-scout')}"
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
        "run", help="collect vacancies, evaluate the new ones and send a digest"
    )
    add_workspace_option(run)
    run.add_argument(
        "--no-send", action="store_true", help="only archive the digest in digests/"
    )
    rescore = commands.add_parser(
        "rescore",
        help="after you change the candidate profile, give the vacancies dropped lately another chance in the next run",
    )
    rescore.add_argument(
        "--days",
        type=day_count,
        default=7,
        help="how many days back a vacancy may have been first found; default: %(default)s",
    )
    add_workspace_option(rescore)
    validate = commands.add_parser(
        "validate",
        help="check the settings, the candidate profile, the sources and the resumes",
    )
    add_workspace_option(validate)
    stats = commands.add_parser(
        "stats",
        help="show what the last runs found, dropped and spent",
    )
    stats.add_argument(
        "--runs",
        type=positive_number,
        default=DEFAULT_STATS_RUNS,
        metavar="N",
        help=f"how many, the latest at the end; default: {DEFAULT_STATS_RUNS}",
    )
    add_workspace_option(stats)
    telegram = commands.add_parser("telegram", help="check the Telegram bot")
    test = telegram.add_subparsers(dest="action", required=True).add_parser(
        "test", help="send a test message to your chat"
    )
    add_workspace_option(test)
    sources = commands.add_parser("sources", help="change the workspace's sources")
    add = sources.add_subparsers(dest="action", required=True).add_parser(
        "add",
        help="check that a company's board or a Telegram channel answers and add it to sources.toml",
    )
    add.add_argument("url", help="the board or any vacancy on it, or t.me/<channel>")
    add.add_argument(
        "--company",
        type=company_name,
        help="the employer's name; default: as the board gives it, or else from the URL",
    )
    add.add_argument(
        "--force",
        action="store_true",
        help="add the source even if it does not answer or is empty",
    )
    add_workspace_option(add)
    schedule = commands.add_parser(
        "schedule", help="run the workspace at the times in its settings"
    )
    actions = schedule.add_subparsers(dest="action", required=True)
    for action, summary in (
        ("install", "start the scheduled runs, or apply new times"),
        ("uninstall", "stop this workspace's scheduled runs"),
        ("status", "show what is installed for this workspace"),
    ):
        add_workspace_option(actions.add_parser(action, help=summary))
    return parser


def company_name(value: str) -> str:
    if not (name := value.strip()):
        raise argparse.ArgumentTypeError("must not be empty")
    return name


def positive_number(value: str) -> int:
    if not value.isdecimal() or not (number := int(value)):
        raise argparse.ArgumentTypeError("must be a positive whole number")
    return number


def day_count(value: str) -> int:
    if (days := positive_number(value)) > MAX_RESCORE_DAYS:
        raise argparse.ArgumentTypeError(f"must be at most {MAX_RESCORE_DAYS}")
    return days


def add_workspace_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--workspace", type=Path, default=Path(), help="default: the current folder"
    )


def init_command(folder: Path, machine: Machine) -> int:
    created = init_workspace(folder)
    print(f"Workspace: {folder}")
    print(
        f"Created: {', '.join(created)}"
        if created
        else "Nothing to create: every file is already there"
    )
    warn_if_unreachable(machine, folder)
    return 0


def validate_command(folder: Path) -> int:
    try:
        load_workspace(folder)
    except WorkspaceError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"No problems found: {folder}")
    return 0


def stats_command(folder: Path, number: int) -> int:
    """The settings and the candidate profile may be broken: the history does not depend on them."""
    try:
        check_is_workspace(folder)
    except WorkspaceError as error:
        print(error, file=sys.stderr)
        return 2
    runs = []
    if (folder / DB_FILE).is_file():
        with open_store(folder / DB_FILE) as store:
            runs = store.runs()[-number:]
    print(render_stats(runs))
    return 0


def run_command(
    folder: Path,
    http: httpx.Client,
    evaluator: Evaluator,
    now: Callable[[], datetime],
    *,
    send: bool,
) -> int:
    try:
        check_is_workspace(folder)
    except WorkspaceError as error:
        print(error, file=sys.stderr)
        return 2
    bot = None
    try:
        if send:
            bot = TelegramBot(http, load_secrets(folder / ENV_FILE))
        workspace = load_workspace(folder)
    except (WorkspaceError, MissingSecretsError) as error:
        report_failed_run(folder, bot, str(error), now())
        return 2
    try:
        result = run(workspace, http, evaluator, now, bot)
    except RunInProgressError as error:
        print(f"Not started: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001 - a scheduled run must not fail silently, whatever broke
        first_line = next(iter(str(error).splitlines()), "")
        reason = f"{type(error).__name__}: {first_line}"
        report_failed_run(folder, bot, reason, now(), traceback.format_exc())
        return 1
    for failure in result.failures:
        log_failure(folder, f"failed: {failure}", now())
    print(f"Digest: {result.digest_file}")
    return 1 if result.failures else 0


def rescore_command(folder: Path, days: int, now: datetime) -> int:
    try:
        moved = rescore(load_workspace(folder), now - timedelta(days=days), now)
    except WorkspaceError as error:
        print(error, file=sys.stderr)
        return 2
    except RunInProgressError as error:
        print(f"Not started: {error}", file=sys.stderr)
        return 2
    print(
        f"Carried over to the next run: {moved['filtered']} dropped by a hard condition, "
        f"{moved['triaged_out']} by triage"
    )
    return 0


def report_failed_run(
    folder: Path, bot: TelegramBot | None, reason: str, now: datetime, details: str = ""
) -> None:
    """Log that the run failed before it could send a digest, and tell the candidate's chat if there is a `bot`."""
    log_failure(folder, f"Run failed: {reason}", now, details)
    if bot is None:
        return
    short = reason[:FAILURE_MESSAGE_LENGTH]
    try:
        bot.send(escape(f"❌ Run failed: {short}\nLog: {folder / LOG_FILE}"))
    except TelegramError as error:
        log_failure(folder, f"failure message not sent: {error}", now)


def log_failure(folder: Path, failure: str, now: datetime, details: str = "") -> None:
    """Report the failure on stderr and in the workspace's log. `details` go to the log only."""
    print(failure, file=sys.stderr)
    path = folder / LOG_FILE
    try:
        path.parent.mkdir(exist_ok=True)
        with path.open("a", encoding="utf-8") as log:
            log.write(
                f"{now.astimezone().isoformat(timespec='seconds')} {failure}\n{details}"
            )
    except OSError as error:
        print(f"{path}: {error}\n{details}", file=sys.stderr)


def sources_add_command(
    folder: Path, http: httpx.Client, url: str, company: str | None, *, force: bool
) -> int:
    try:
        print(add_source(folder, http, url, company, force=force))
    except WorkspaceError as error:
        print(error, file=sys.stderr)
        return 2
    except NotAddedError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def schedule_command(folder: Path, machine: Machine, action: str) -> int:
    try:
        entries = scheduler(machine, folder)
        match action:
            case "install":
                # All of it: with a mistake in any file, every scheduled run would fail.
                times = load_workspace(folder).settings.schedule.times
                warn_if_unreachable(machine, folder)
                print(entries.install(times))
            case "uninstall":
                print(entries.uninstall())
            case _:
                print(entries.status())
    except WorkspaceError as error:
        print(error, file=sys.stderr)
        return 2
    except (ScheduleError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def warn_if_unreachable(machine: Machine, folder: Path) -> None:
    if warning := unreachable_folder_warning(machine, folder):
        print(warning, file=sys.stderr)


def telegram_test_command(folder: Path, http: httpx.Client) -> int:
    try:
        bot = TelegramBot(http, load_secrets(folder / ENV_FILE))
        bot.send("cv-job-scout can send messages to this chat.")
    except MissingSecretsError as error:
        print(error, file=sys.stderr)
        return 2
    except TelegramError as error:
        print(error, file=sys.stderr)
        return 1
    print("Test message sent")
    return 0
