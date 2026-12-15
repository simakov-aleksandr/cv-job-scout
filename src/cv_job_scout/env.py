"""The workspace's `.env`: secrets kept apart from the settings."""

from pathlib import Path


def read_env(path: Path) -> dict[str, str]:
    """KEY=VALUE lines, without `#` comments, `export ` prefixes and quotes around values. No file, no values."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    # -sig: some Windows editors start the file with a byte order mark.
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, separator, value = line.partition("=")
        if separator and not key.strip().startswith("#"):
            name = key.strip().removeprefix("export ").strip()
            values[name] = value.strip().strip("'\"")
    return values
