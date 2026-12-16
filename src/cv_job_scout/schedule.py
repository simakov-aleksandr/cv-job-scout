"""Starts a workspace's runs at its times, through the scheduler of the candidate's system."""

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from cv_job_scout.workspace import LOG_FILE, SCHEDULE_LOG

# Seconds launchd has to stop a run that is going. It kills one that takes longer than 20.
STOP_TIMEOUT = 30


class ScheduleError(Exception):
    """The scheduler's entries could not be changed. The message says why."""


def call(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, capture_output=True, encoding="utf-8", errors="replace", check=False
    )


@dataclass(frozen=True)
class Machine:
    """What scheduling needs to know about the candidate's computer, and how it runs commands there."""

    # As `sys.platform` names it.
    platform: str
    home: Path
    uid: int
    # The PATH of the shell that the command was started from.
    search_path: str
    call: Callable[[list[str]], subprocess.CompletedProcess[str]] = call
    sleep: Callable[[float], None] = time.sleep


def this_machine() -> Machine:
    # Windows has no user ids, and nothing there needs one.
    uid = os.getuid() if sys.platform != "win32" else 0
    return Machine(sys.platform, Path.home().resolve(), uid, os.environ.get("PATH", ""))


class Scheduler(Protocol):
    """The entries of one workspace. Each method returns what to tell the candidate, or raises ScheduleError."""

    def install(self, times: list[str]) -> str: ...

    def uninstall(self) -> str: ...

    def status(self) -> str: ...


def scheduler(machine: Machine, workspace: Path) -> Scheduler:
    """The one of the machine's system. Raises ScheduleError when there is none."""
    match machine.platform:
        case "darwin":
            return Launchd(machine, workspace)
        case "linux":
            return Systemd(machine, workspace)
        case "win32":
            return TaskScheduler(machine, workspace)
    raise ScheduleError(f"cannot schedule runs on {machine.platform}")


def unreachable_folder_warning(machine: Machine, workspace: Path) -> str | None:
    """What to tell the candidate when macOS keeps launchd out of the workspace."""
    if machine.platform != "darwin":
        return None
    for name in ("Desktop", "Documents"):
        # macOS takes ~/desktop for the same folder.
        protected = Path(str(machine.home / name).casefold())
        if Path(str(workspace).casefold()).is_relative_to(protected):
            return (
                f"Warning: the workspace is under ~/{name}, which macOS does not let scheduled runs read. "
                "Move it, for example to ~/cv-job-scout, before you schedule it."
            )
    return None


@dataclass(frozen=True)
class Launchd:
    """A LaunchAgent. launchd runs a time missed in sleep once the Mac wakes."""

    machine: Machine
    workspace: Path

    @property
    def label(self) -> str:
        return entry_name(self.workspace)

    @property
    def agent(self) -> Path:
        return self.machine.home / "Library" / "LaunchAgents" / f"{self.label}.plist"

    @property
    def domain(self) -> str:
        return f"gui/{self.machine.uid}"

    def install(self, times: list[str]) -> str:
        command, search_path = scheduled_command(self.machine, self.workspace)
        log = str(make_log_folder(self.workspace))
        plist = plistlib.dumps(
            {
                "Label": self.label,
                "ProgramArguments": command,
                "EnvironmentVariables": {"PATH": search_path},
                "StartCalendarInterval": [
                    {"Hour": int(time[:2]), "Minute": int(time[3:])} for time in times
                ],
                "StandardOutPath": log,
                "StandardErrorPath": log,
            }
        )
        self.unload()
        self.agent.parent.mkdir(parents=True, exist_ok=True)
        self.agent.write_bytes(plist)
        check_call(
            self.machine, ["launchctl", "bootstrap", self.domain, str(self.agent)]
        )
        return f"Installed: {self.agent}\nRuns at: {', '.join(times)}"

    def uninstall(self) -> str:
        was_loaded = self.unload()
        if not self.agent.exists() and not was_loaded:
            return nothing_installed(self.workspace)
        self.agent.unlink(missing_ok=True)
        return f"Removed: {self.agent}"

    def status(self) -> str:
        if not self.agent.exists():
            return nothing_installed(self.workspace)
        plist = plistlib.loads(self.agent.read_bytes())
        times = [
            f"{time['Hour']:02}:{time['Minute']:02}"
            for time in plist["StartCalendarInterval"]
        ]
        return status_text(self.agent, times, active=self.is_loaded())

    def is_loaded(self) -> bool:
        return exits_with_zero(
            self.machine, ["launchctl", "print", f"{self.domain}/{self.label}"]
        )

    def unload(self) -> bool:
        """Returns whether there was anything to unload. A run that is going is stopped."""
        if not self.is_loaded():
            return False
        completed = start(
            self.machine, ["launchctl", "bootout", f"{self.domain}/{self.label}"]
        )
        # With a run going, bootout may return, even with an error, before the run has stopped.
        for _ in range(STOP_TIMEOUT):
            if not self.is_loaded():
                return True
            self.machine.sleep(1)
        reason = (completed.stderr or completed.stdout).strip()
        raise ScheduleError(f"launchd has not unloaded {self.label}: {reason}")


@dataclass(frozen=True)
class Systemd:
    """A user service and the timer that starts it."""

    machine: Machine
    workspace: Path

    @property
    def service(self) -> Path:
        return self.unit("service")

    @property
    def timer(self) -> Path:
        return self.unit("timer")

    def unit(self, kind: str) -> Path:
        units = self.machine.home / ".config" / "systemd" / "user"
        return units / f"{entry_name(self.workspace)}.{kind}"

    @property
    def stamp(self) -> Path:
        """Where systemd keeps the time of the last run, to start the runs missed since."""
        timers = self.machine.home / ".local" / "share" / "systemd" / "timers"
        return timers / f"stamp-{self.timer.name}"

    def install(self, times: list[str]) -> str:
        command, search_path = scheduled_command(self.machine, self.workspace)
        log = make_log_folder(self.workspace)
        self.service.parent.mkdir(parents=True, exist_ok=True)
        self.service.write_text(
            service_unit(self.workspace, command, search_path, log), encoding="utf-8"
        )
        self.timer.write_text(timer_unit(self.workspace, times), encoding="utf-8")
        self.systemctl("daemon-reload")
        self.systemctl("enable", self.timer.name)
        # Without this, a new time that has already passed today would start a run at once.
        self.stamp.unlink(missing_ok=True)
        # Not `enable --now`: a timer that is already going would keep its old times.
        self.systemctl("restart", self.timer.name)
        return (
            f"Installed: {self.timer}\nRuns at: {', '.join(times)}\n"
            "Runs start only while you are logged in, unless you turn on `loginctl enable-linger`."
        )

    def uninstall(self) -> str:
        if not self.timer.exists() and not self.service.exists():
            return nothing_installed(self.workspace)
        if self.timer.exists():
            self.systemctl("disable", "--now", self.timer.name)
        self.timer.unlink(missing_ok=True)
        self.service.unlink(missing_ok=True)
        self.stamp.unlink(missing_ok=True)
        self.systemctl("daemon-reload")
        return f"Removed: {self.timer}"

    def status(self) -> str:
        if not self.timer.exists():
            return nothing_installed(self.workspace)
        times = [
            line.removeprefix(ON_CALENDAR).removesuffix(":00")
            for line in self.timer.read_text(encoding="utf-8").splitlines()
            if line.startswith(ON_CALENDAR)
        ]
        active = exits_with_zero(
            self.machine, ["systemctl", "--user", "is-active", self.timer.name]
        )
        return status_text(self.timer, times, active=active)

    def systemctl(self, *arguments: str) -> None:
        check_call(self.machine, ["systemctl", "--user", *arguments])


ON_CALENDAR = "OnCalendar=*-*-* "


def service_unit(
    workspace: Path, command: list[str], search_path: str, log: Path
) -> str:
    program, *arguments = command
    # systemd expands `$` in the arguments only.
    words = [program, *(argument.replace("$", "$$") for argument in arguments)]
    return f"""\
[Unit]
Description=cv-job-scout run in {literal(workspace)}

[Service]
Type=oneshot
Environment={quoted(f"PATH={search_path}")}
ExecStart={" ".join(map(quoted, words))}
StandardOutput=append:{literal(log)}
StandardError=append:{literal(log)}
"""


def timer_unit(workspace: Path, times: list[str]) -> str:
    calendar = "\n".join(f"{ON_CALENDAR}{time}:00" for time in times)
    # Persistent: a time missed while the computer was off runs after it starts.
    return f"""\
[Unit]
Description=cv-job-scout schedule of {literal(workspace)}

[Timer]
{calendar}
Persistent=true

[Install]
WantedBy=timers.target
"""


def literal(value: object) -> str:
    """As a whole systemd setting, which has `%` specifiers but no quotes."""
    return str(value).replace("%", "%%")


def quoted(value: str) -> str:
    """As one word of a systemd setting that takes several."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{literal(escaped)}"'


@dataclass(frozen=True)
class TaskScheduler:
    """Windows: the candidate adds the tasks, following printed steps."""

    machine: Machine
    workspace: Path

    def install(self, times: list[str]) -> str:
        name = entry_name(self.workspace)
        scout = (
            shutil.which("cv-job-scout", path=self.machine.search_path)
            or "cv-job-scout"
        )
        run = rf"\"{scout}\" run --workspace \"{self.workspace}\""
        commands = "\n".join(
            f'   schtasks /Create /F /SC DAILY /ST {time} /TN "{name} {time.replace(":", "")}" /TR "{run}"'
            for time in times
        )
        return f"""\
Nothing is installed yet: on Windows you add the runs to Task Scheduler yourself.
1. Open Command Prompt (cmd, not PowerShell).
2. Run:
{commands}
3. To check the result, run a task now:
   schtasks /Run /TN "{name} {times[0].replace(":", "")}"
A run that fails writes why to {self.workspace / LOG_FILE}.
If you change the times, delete the old tasks in Task Scheduler (taskschd.msc) first."""

    def uninstall(self) -> str:
        return f"Delete the tasks in Task Scheduler (taskschd.msc): {self.tasks}"

    def status(self) -> str:
        return f"Look in Task Scheduler (taskschd.msc): {self.tasks}"

    @property
    def tasks(self) -> str:
        return f"this workspace's start with {entry_name(self.workspace)}"


def entry_name(workspace: Path) -> str:
    """The same for the same absolute path, so that each workspace has entries of its own."""
    path_hash = hashlib.sha256(str(workspace).encode()).hexdigest()
    return f"cv-job-scout.{path_hash[:8]}"


def scheduled_command(machine: Machine, workspace: Path) -> tuple[list[str], str]:
    """The command that runs the workspace, and the PATH it needs: the scheduler's own one has neither `claude` nor
    what `claude` starts, such as node.
    """
    folders = [
        str(Path(folder).absolute())
        for folder in machine.search_path.split(os.pathsep)
        if folder
    ]
    search_path = os.pathsep.join(folders)
    scout = shutil.which("cv-job-scout", path=search_path)
    claude = shutil.which("claude", path=search_path)
    if scout is None or claude is None:
        missing = "cv-job-scout" if scout is None else "claude"
        raise ScheduleError(f"{missing} is not on PATH, so a scheduled run cannot work")
    return [scout, "run", "--workspace", str(workspace)], search_path


def make_log_folder(workspace: Path) -> Path:
    """The schedulers write the log but do not make its folder. Returns the log's path."""
    log = workspace / SCHEDULE_LOG
    log.parent.mkdir(exist_ok=True)
    return log


def nothing_installed(workspace: Path) -> str:
    return f"Nothing is installed for {workspace}"


def status_text(entry: Path, times: list[str], *, active: bool) -> str:
    state = "yes" if active else "no, run `cv-job-scout schedule install` again"
    return f"Installed: {entry}\nRuns at: {', '.join(times)}\nActive: {state}"


def check_call(machine: Machine, command: list[str]) -> None:
    """Run the command. Raises ScheduleError when it fails."""
    completed = start(machine, command)
    if completed.returncode != 0:
        reason = (completed.stderr or completed.stdout).strip()
        raise ScheduleError(
            f"`{' '.join(command)}` exited with code {completed.returncode}: {reason}"
        )


def exits_with_zero(machine: Machine, command: list[str]) -> bool:
    return start(machine, command).returncode == 0


def start(machine: Machine, command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return machine.call(command)
    except OSError as error:
        raise ScheduleError(f"cannot start {command[0]}: {error}") from error
