"""What the pydantic models of workspace files and of model answers share."""

from pydantic import ValidationError


def check_listed_once(names: list[str]) -> None:
    """Raise a ValueError that names the repeated ones, if any."""
    if repeated := sorted({name for name in names if names.count(name) > 1}):
        raise ValueError(f"listed more than once: {', '.join(repeated)}")


def problems(error: ValidationError) -> list[str]:
    """One line per invalid field: where it is and what is wrong with it."""
    return [
        f"{'.'.join(map(str, detail['loc']))}: {detail['msg'].removeprefix('Value error, ')}"
        for detail in error.errors()
    ]
