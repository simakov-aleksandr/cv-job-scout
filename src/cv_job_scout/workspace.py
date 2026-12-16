"""The workspace: one folder per candidate with their settings, candidate profile, sources, resumes and
results."""

import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from pydantic import BaseModel, ValidationError

from cv_job_scout.profile import CandidateProfile
from cv_job_scout.settings import Settings
from cv_job_scout.sources.config import Sources
from cv_job_scout.validation import problems as validation_problems

SETTINGS_FILE = "cv-job-scout.toml"
PROFILE_FILE = "profile.toml"
SOURCES_FILE = "sources.toml"
RESUMES_DIR = "resumes"
ENV_FILE = ".env"
DB_FILE = Path("data", "cv-job-scout.db")
LOG_FILE = Path("logs", "cv-job-scout.log")
# What the system's scheduler captures of a run's output.
SCHEDULE_LOG = Path("logs", "schedule.log")
TEMPLATES = (SETTINGS_FILE, PROFILE_FILE, SOURCES_FILE)


class WorkspaceError(Exception):
    """The workspace cannot be used. The message has one line per problem, each naming the file and the field."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))


@dataclass(frozen=True)
class Workspace:
    folder: Path
    settings: Settings
    profile: CandidateProfile
    sources: Sources
    # The full text of each resume, by the resume's name.
    resume_texts: dict[str, str]

    @property
    def db_path(self) -> Path:
        return self.folder / DB_FILE

    @property
    def lock_path(self) -> Path:
        return self.folder / "data" / "run.lock"

    @property
    def runs_dir(self) -> Path:
        return self.folder / "data" / "runs"

    @property
    def digests_dir(self) -> Path:
        return self.folder / "digests"

    def prompt(self, name: str) -> str:
        """The workspace's own `prompts/<name>.md` if it has one, otherwise the packaged prompt."""
        override = self.folder / "prompts" / f"{name}.md"
        if override.is_file():
            return override.read_text(encoding="utf-8")
        return packaged_text("prompts", f"{name}.md")


def init_workspace(folder: Path) -> list[str]:
    """Create the workspace's skeleton and return the names of what was created. Existing files are left alone."""
    created: list[str] = []
    resumes = folder / RESUMES_DIR
    if not resumes.is_dir():
        resumes.mkdir(parents=True)
        created.append(f"{RESUMES_DIR}/")
    for name in TEMPLATES:
        path = folder / name
        if not path.exists():
            path.write_text(packaged_text("templates", name), encoding="utf-8")
            created.append(name)
    return created


def check_is_workspace(folder: Path) -> None:
    """Raises WorkspaceError when the folder is something else."""
    if not (folder / SETTINGS_FILE).is_file():
        raise WorkspaceError(
            [
                f"{folder} is not a workspace: it has no {SETTINGS_FILE}. Create one with `cv-job-scout init {folder}`."
            ]
        )


def load_workspace(folder: Path) -> Workspace:
    """Read and check every file of the workspace. Raises WorkspaceError with all the problems found."""
    check_is_workspace(folder)
    problems: list[str] = []
    settings = read_toml(folder, SETTINGS_FILE, Settings, problems)
    profile = read_toml(folder, PROFILE_FILE, CandidateProfile, problems)
    sources = read_toml(folder, SOURCES_FILE, Sources, problems)
    resume_texts = read_resumes(folder, profile, problems) if profile else {}
    if problems or settings is None or profile is None or sources is None:
        raise WorkspaceError(problems)
    return Workspace(folder, settings, profile, sources, resume_texts)


def load_sources(folder: Path) -> tuple[Settings, Sources]:
    """Only the settings and the sources: the rest of the workspace may be incomplete. Raises WorkspaceError."""
    check_is_workspace(folder)
    problems: list[str] = []
    settings = read_toml(folder, SETTINGS_FILE, Settings, problems)
    sources = read_toml(folder, SOURCES_FILE, Sources, problems)
    if settings is None or sources is None:
        raise WorkspaceError(problems)
    return settings, sources


def read_toml[Model: BaseModel](
    folder: Path, name: str, model: type[Model], problems: list[str]
) -> Model | None:
    """The file as `model`, or None with what is wrong with it added to `problems`."""
    try:
        return model.model_validate(
            tomllib.loads((folder / name).read_text(encoding="utf-8"))
        )
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        problems.append(f"{name}: {error}")
    except ValidationError as error:
        problems += [f"{name}: {problem}" for problem in validation_problems(error)]
    return None


def read_resumes(
    folder: Path, profile: CandidateProfile, problems: list[str]
) -> dict[str, str]:
    texts: dict[str, str] = {}
    for index, resume in enumerate(profile.resumes):
        try:
            texts[resume.name] = (folder / resume.file).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            problems.append(f"{PROFILE_FILE}: resumes.{index}.file: {error}")
    return texts


def packaged_text(directory: str, name: str) -> str:
    return (resources.files("cv_job_scout") / directory / name).read_text(
        encoding="utf-8"
    )
