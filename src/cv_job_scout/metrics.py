"""Reads the runs' metrics: alerts about a run that is unlike the ones before it, and the `stats` report."""

from collections import Counter
from collections.abc import Sequence

from cv_job_scout.models import Run, RunMetrics
from cv_job_scout.settings import AlertSettings


def alerts(
    runs: Sequence[Run], current: RunMetrics, settings: AlertSettings
) -> list[str]:
    """What has changed for the worse or sharply, one line each. `runs` are the earlier ones, oldest first.

    Only finished runs are compared with: one that failed may have stopped halfway.
    """
    earlier = [run.metrics for run in runs if run.status == "done"]
    known = [metrics for metrics in earlier if metrics]
    found = (
        pass_rate_alert(known, current, settings),
        empty_digest_alert(earlier, current, settings),
        token_alert(known, current, settings),
    )
    return [alert for alert in found if alert]


def pass_rate_alert(
    earlier: Sequence[RunMetrics], current: RunMetrics, settings: AlertSettings
) -> str | None:
    """Runs that triaged too few vacancies say nothing about the rate, the current one included."""
    if current.triaged < settings.min_triaged:
        return None
    rates = [
        metrics.passed / metrics.triaged
        for metrics in earlier
        if metrics.triaged >= settings.min_triaged
    ][-settings.window :]
    if not rates:
        return None
    rate, usual = current.passed / current.triaged, sum(rates) / len(rates)
    # Rounded: 0.35 - 0.1 is a little less than 0.25 in floats.
    if round(abs(rate - usual), 9) < settings.pass_rate_change:
        return None
    return (
        f"{rate:.0%} of vacancies passed triage, {usual:.0%} on average"
        f" in {last_runs(len(rates))} that count{'s' if len(rates) == 1 else ''}"
    )


def empty_digest_alert(
    earlier: Sequence[RunMetrics | None], current: RunMetrics, settings: AlertSettings
) -> str | None:
    streak = 0
    for metrics in (current, *reversed(earlier)):
        # A run from before there were metrics ends the row too.
        if metrics is None or metrics.notified:
            break
        streak += 1
    if streak < settings.empty_digest_runs:
        return None
    in_a_row = "in this run" if streak == 1 else f"{streak} runs in a row"
    return f"nothing got into the digest {in_a_row}"


def token_alert(
    earlier: Sequence[RunMetrics], current: RunMetrics, settings: AlertSettings
) -> str | None:
    """A run with nothing to evaluate spends nothing, which says nothing about the usual spend."""
    spends = [metrics.tokens for metrics in earlier if metrics.tokens][
        -settings.window :
    ]
    if not spends:
        return None
    usual = sum(spends) / len(spends)
    if current.tokens < settings.token_jump * usual:
        return None
    return (
        f"the run spent {current.tokens:,} tokens, {current.tokens / usual:.1f} times the average"
        f" of {last_runs(len(spends))} that spent any"
    )


def last_runs(count: int) -> str:
    return "the last run" if count == 1 else f"the last {count} runs"


def render_stats(runs: Sequence[Run]) -> str:
    """The runs in the order given, as text."""
    if not runs:
        return "No runs yet"
    return "\n\n".join("\n".join(run_lines(run)) for run in runs)


def run_lines(run: Run) -> list[str]:
    lines = [
        f"Run {run.id}, {run.started_at.astimezone():%Y-%m-%d %H:%M}, {run.status}"
    ]
    metrics = run.metrics
    if metrics is None:
        return [*lines, "  No metrics"]
    lines.append(
        f"  Collected {metrics.collected}, dropped by hard conditions {metrics.filtered.total()},"
        f" triaged {metrics.triaged}, duplicates {metrics.duplicates}, passed {metrics.passed}, scored {metrics.scored},"
        f" notified {metrics.notified}"
    )
    if metrics.filtered:
        lines.append(f"  Hard conditions: {by_count(metrics.filtered)}")
    if metrics.rejected:
        lines.append(f"  Rejection reasons: {by_count(metrics.rejected)}")
    lines.append(f"  Tokens: {metrics.tokens:,}")
    lines += [
        f"    {usage.model}: {usage.total:,} (input {usage.input_tokens:,}, output {usage.output_tokens:,},"
        f" cache read {usage.cache_read_tokens:,}, cache write {usage.cache_creation_tokens:,})"
        for usage in metrics.usage
    ]
    return lines


def by_count[Name: str](counts: Counter[Name]) -> str:
    """The most frequent first."""
    return ", ".join(f"{name} {count}" for name, count in counts.most_common())
