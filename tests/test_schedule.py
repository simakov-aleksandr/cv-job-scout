"""`schedule install`, `uninstall` and `status`, and the warning about folders launchd cannot reach."""

import os
import plistlib
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from cv_job_scout.cli import main
from cv_job_scout.schedule import Machine

# launchd and systemd entries hold POSIX paths, which a test on Windows cannot make.
posix_only = pytest.mark.skipif(os.name == "nt", reason="needs POSIX paths")

TWO_TIMES = '[schedule]\ntimes = ["08:05", "19:30"]\n'


@dataclass
class FakeSystem:
    """A home folder, and the launchd and systemd of its owner. `broken` makes the commands that start entries fail.

    `stopping` is how many seconds launchd takes to stop a run that is going when its agent is unloaded.
    """

    home: Path
    platform: str
    search_path: str
    loaded: set[str] = field(default_factory=set)
    calls: list[list[str]] = field(default_factory=list)
    broken: bool = False
    stopping: float = 0

    def machine(self) -> Machine:
        return Machine(
            self.platform, self.home, 501, self.search_path, self.call, self.sleep
        )

    def sleep(self, seconds: float) -> None:
        self.stopping -= seconds
        if self.stopping <= 0:
            self.loaded.clear()

    def call(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(command)
        done = self.launchctl if command[0] == "launchctl" else self.systemctl
        ok = done(command[1:])
        return subprocess.CompletedProcess(command, 0 if ok else 5, "", "no luck")

    def launchctl(self, arguments: list[str]) -> bool:
        match arguments:
            case ["bootstrap", "gui/501", file]:
                label = plistlib.loads(Path(file).read_bytes())["Label"]
                if self.broken or label in self.loaded:
                    return False
                self.loaded.add(label)
                return True
            case ["bootout", target] if self.stopping > 0:
                return False
            case ["bootout", target]:
                self.loaded.remove(target.removeprefix("gui/501/"))
                return True
            case ["print", target]:
                return target.removeprefix("gui/501/") in self.loaded
        raise AssertionError(arguments)

    def systemctl(self, arguments: list[str]) -> bool:
        units = self.home / ".config" / "systemd" / "user"
        match arguments:
            case ["--user", "daemon-reload"]:
                return True
            case ["--user", "enable", timer]:
                return (units / timer).is_file()
            case ["--user", "restart", timer]:
                if self.broken:
                    return False
                self.loaded.add(timer)
                return True
            case ["--user", "disable", "--now", timer]:
                self.loaded.discard(timer)
                return (units / timer).is_file()
            case ["--user", "is-active", timer]:
                return timer in self.loaded
        raise AssertionError(arguments)

    def schedule(self, action: str, workspace: Path) -> int:
        return main(
            ["schedule", action, "--workspace", str(workspace)], machine=self.machine()
        )

    def files(self, folder: str) -> list[Path]:
        return sorted((self.home / folder).glob("*"))


@pytest.fixture
def bin_folder(tmp_path: Path) -> Path:
    """Where `cv-job-scout` and `claude` are installed."""
    folder = tmp_path / "tools" / "bin"
    folder.mkdir(parents=True)
    for name in ("cv-job-scout", "claude"):
        executable = folder / (f"{name}.exe" if os.name == "nt" else name)
        executable.touch(mode=0o755)
    return folder


def system(tmp_path: Path, platform: str, bin_folder: Path) -> FakeSystem:
    home = tmp_path / "home"
    home.mkdir()
    return FakeSystem(home, platform, os.pathsep.join([str(bin_folder), "/usr/bin"]))


@pytest.fixture
def mac(tmp_path: Path, bin_folder: Path) -> FakeSystem:
    return system(tmp_path, "darwin", bin_folder)


@pytest.fixture
def unusual(workspace_folder: Path) -> Path:
    """A workspace that runs twice a day, in a folder whose name needs escaping."""
    folder = workspace_folder.rename(
        workspace_folder.with_name("jöb späce & 100% $HOME")
    )
    (folder / "cv-job-scout.toml").write_text(TWO_TIMES, encoding="utf-8")
    return folder


AGENTS = "Library/LaunchAgents"


@posix_only
def test_install_on_macos_loads_an_agent_that_runs_the_workspace_at_its_times(
    mac: FakeSystem, unusual: Path, bin_folder: Path
) -> None:
    assert mac.schedule("install", unusual) == 0

    [agent] = mac.files(AGENTS)
    assert agent.name.startswith("cv-job-scout.")
    log = str(unusual / "logs" / "schedule.log")
    assert plistlib.loads(agent.read_bytes()) == {
        "Label": agent.stem,
        "ProgramArguments": [
            str(bin_folder / "cv-job-scout"),
            "run",
            "--workspace",
            str(unusual),
        ],
        "EnvironmentVariables": {"PATH": f"{bin_folder}:/usr/bin"},
        "StartCalendarInterval": [
            {"Hour": 8, "Minute": 5},
            {"Hour": 19, "Minute": 30},
        ],
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }
    assert mac.loaded == {agent.stem}
    assert (unusual / "logs").is_dir()


@posix_only
def test_install_again_replaces_the_agent_with_the_new_times(
    mac: FakeSystem, unusual: Path
) -> None:
    mac.schedule("install", unusual)
    (unusual / "cv-job-scout.toml").write_text("", encoding="utf-8")

    assert mac.schedule("install", unusual) == 0

    [agent] = mac.files(AGENTS)
    assert plistlib.loads(agent.read_bytes())["StartCalendarInterval"] == [
        {"Hour": 9, "Minute": 0},
        {"Hour": 18, "Minute": 0},
    ]
    assert mac.loaded == {agent.stem}


@posix_only
def test_install_and_uninstall_wait_for_a_run_that_is_going_to_stop(
    mac: FakeSystem, unusual: Path
) -> None:
    mac.schedule("install", unusual)

    mac.stopping = 15
    assert mac.schedule("install", unusual) == 0
    assert len(mac.loaded) == 1

    mac.stopping = 15
    assert mac.schedule("uninstall", unusual) == 0
    assert mac.loaded == set()
    assert mac.files(AGENTS) == []


@posix_only
def test_uninstall_keeps_the_agent_when_launchd_does_not_let_go_of_it(
    mac: FakeSystem, unusual: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mac.schedule("install", unusual)
    mac.stopping = 1000

    assert mac.schedule("uninstall", unusual) == 1

    assert "no luck" in capsys.readouterr().err
    assert len(mac.files(AGENTS)) == 1


@posix_only
def test_install_again_on_linux_does_not_make_up_for_times_before_it(
    tmp_path: Path, bin_folder: Path, unusual: Path
) -> None:
    linux = system(tmp_path, "linux", bin_folder)
    linux.schedule("install", unusual)
    [_, timer] = linux.files(UNITS)
    # systemd keeps the time of the last run here and starts whatever was due since.
    stamp = linux.home / ".local/share/systemd/timers" / f"stamp-{timer.name}"
    stamp.parent.mkdir(parents=True)
    stamp.touch()

    assert linux.schedule("install", unusual) == 0

    assert not stamp.exists()


@pytest.fixture
def second(workspace_folder: Path, tmp_path: Path) -> Path:
    """Another complete workspace, next to the first."""
    return Path(shutil.copytree(workspace_folder, tmp_path / "second"))


@posix_only
@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_uninstalling_one_workspace_leaves_the_other(
    tmp_path: Path,
    bin_folder: Path,
    workspace_folder: Path,
    second: Path,
    platform: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    computer = system(tmp_path, platform, bin_folder)
    folder = AGENTS if platform == "darwin" else UNITS
    computer.schedule("install", workspace_folder)
    files, loaded = computer.files(folder), set(computer.loaded)
    assert computer.schedule("install", second) == 0
    assert len(computer.files(folder)) == 2 * len(files)
    assert len(computer.loaded) == 2

    # The workspace's own folder may be gone by then.
    shutil.rmtree(second)
    assert computer.schedule("uninstall", second) == 0

    assert computer.files(folder) == files
    assert computer.loaded == loaded
    capsys.readouterr()
    assert computer.schedule("uninstall", second) == 0
    assert "Nothing is installed" in capsys.readouterr().out


@posix_only
@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_status_shows_the_entry_its_times_and_whether_it_is_active(
    tmp_path: Path,
    bin_folder: Path,
    unusual: Path,
    platform: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    computer = system(tmp_path, platform, bin_folder)
    assert computer.schedule("status", unusual) == 0
    assert "Nothing is installed" in capsys.readouterr().out

    computer.schedule("install", unusual)
    capsys.readouterr()
    assert computer.schedule("status", unusual) == 0
    shown = capsys.readouterr().out
    assert str(computer.home) in shown
    assert "08:05, 19:30" in shown
    assert "Active: yes" in shown

    computer.loaded.clear()
    assert computer.schedule("status", unusual) == 0
    assert "Active: no" in capsys.readouterr().out


UNITS = ".config/systemd/user"


@posix_only
def test_install_on_linux_starts_a_timer_for_a_service_that_runs_the_workspace(
    tmp_path: Path, bin_folder: Path, unusual: Path
) -> None:
    linux = system(tmp_path, "linux", bin_folder)

    assert linux.schedule("install", unusual) == 0

    service, timer = linux.files(UNITS)
    assert (service.suffix, timer.suffix) == (".service", ".timer")
    assert service.stem == timer.stem
    parent = unusual.parent
    assert service.read_text(encoding="utf-8") == (
        "[Unit]\n"
        f"Description=cv-job-scout run in {parent}/jöb späce & 100%% $HOME\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f'Environment="PATH={bin_folder}:/usr/bin"\n'
        f'ExecStart="{bin_folder}/cv-job-scout" "run" "--workspace" "{parent}/jöb späce & 100%% $$HOME"\n'
        f"StandardOutput=append:{parent}/jöb späce & 100%% $HOME/logs/schedule.log\n"
        f"StandardError=append:{parent}/jöb späce & 100%% $HOME/logs/schedule.log\n"
    )
    assert timer.read_text(encoding="utf-8") == (
        "[Unit]\n"
        f"Description=cv-job-scout schedule of {parent}/jöb späce & 100%% $HOME\n"
        "\n"
        "[Timer]\n"
        "OnCalendar=*-*-* 08:05:00\n"
        "OnCalendar=*-*-* 19:30:00\n"
        "Persistent=true\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )
    assert linux.calls == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", timer.name],
        ["systemctl", "--user", "restart", timer.name],
    ]
    assert (unusual / "logs").is_dir()


def test_install_on_windows_prints_how_to_schedule_the_workspace(
    tmp_path: Path,
    bin_folder: Path,
    unusual: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    windows = system(tmp_path, "win32", bin_folder)

    assert windows.schedule("install", unusual) == 0

    shown = capsys.readouterr().out
    commands = [line.strip() for line in shown.splitlines() if "/Create" in line]
    assert len(commands) == 2
    for command, time in zip(commands, ("08:05", "19:30"), strict=True):
        assert f"/SC DAILY /ST {time} " in command
        assert f'run --workspace \\"{unusual}\\"' in command
    assert windows.calls == []
    assert windows.files("*") == []

    for action in ("status", "uninstall"):
        assert windows.schedule(action, unusual) == 0
        assert "Task Scheduler" in capsys.readouterr().out


@posix_only
@pytest.mark.parametrize("missing", ["cv-job-scout", "claude"])
def test_install_refuses_when_the_run_would_not_find_its_programs(
    mac: FakeSystem,
    workspace_folder: Path,
    bin_folder: Path,
    missing: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mac.search_path = str(bin_folder)
    (bin_folder / missing).unlink()

    assert mac.schedule("install", workspace_folder) == 1

    assert f"{missing} is not on PATH" in capsys.readouterr().err
    assert mac.files(AGENTS) == []


@posix_only
@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_install_says_why_the_scheduler_refused(
    tmp_path: Path,
    bin_folder: Path,
    workspace_folder: Path,
    platform: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    computer = system(tmp_path, platform, bin_folder)
    computer.broken = True

    assert computer.schedule("install", workspace_folder) == 1

    assert "no luck" in capsys.readouterr().err


def test_install_refuses_a_workspace_that_could_not_run(
    mac: FakeSystem, workspace_folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace_folder / "sources.toml").write_text("unknown = 1\n", encoding="utf-8")

    assert mac.schedule("install", workspace_folder) == 2

    assert "sources.toml: unknown" in capsys.readouterr().err
    assert mac.calls == []


@posix_only
@pytest.mark.parametrize(
    ("typed", "folder"),
    [("Desktop", "Desktop"), ("Documents", "Documents"), ("desktop", "Desktop")],
)
def test_init_and_install_on_macos_warn_about_a_folder_launchd_cannot_reach(
    mac: FakeSystem,
    workspace_folder: Path,
    typed: str,
    folder: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    inside = mac.home / typed / "search"
    shutil.copytree(workspace_folder, inside)

    assert main(["init", str(inside)], machine=mac.machine()) == 0
    assert f"~/{folder}" in capsys.readouterr().err

    assert mac.schedule("install", inside) == 0
    assert f"~/{folder}" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("platform", "folder"), [("darwin", "cv-job-scout"), ("linux", "Desktop/search")]
)
def test_init_does_not_warn_elsewhere(
    tmp_path: Path,
    bin_folder: Path,
    platform: str,
    folder: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    computer = system(tmp_path, platform, bin_folder)

    main(["init", str(computer.home / folder)], machine=computer.machine())

    assert capsys.readouterr().err == ""
