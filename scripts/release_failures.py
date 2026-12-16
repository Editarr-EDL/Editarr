"""Classify failed Editarr release jobs as runner failures or genuine failures."""

from __future__ import annotations

import re
from typing import Any

FAILED = {"failure", "cancelled", "timed_out", "startup_failure", "action_required"}
INFRASTRUCTURE = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"was not acquired by runner",
        r"lost communication with the server",
        r"runner has received a shutdown signal",
        r"hosted runner encountered an error while running your job",
        r"encountered an internal error when running your job",
    )
)
# GitHub adds this to a job whose runner shut down; alone it proves nothing about the build.
COMPANION = re.compile(r"^The operation was canceled\.?$", re.IGNORECASE)
USER_CANCELLED = re.compile(r"\bcancel+ed by\b", re.IGNORECASE)
CANCELLED_BY_PERSON = "cancelled by a person"
PUBLISH_JOB = re.compile(r"^Verify release files v(\d+\.\d+\.\d+)$")
PUBLISH_STEP = "Upload and publish the verified release"
MISSING_FILES = re.compile(r"Missing build artifacts: (.+?)\.(?:\s|$)")
ARTIFACT = re.compile(r"editarr-v(\d+\.\d+\.\d+)-(macos|windows|linux)")
BUILD_JOBS = {"macos": "Build macOS", "windows": "Build Windows", "linux": "Build Linux"}
SETTLED = {None, "skipped", "cancelled"}


def _first_line(message: str) -> str:
    return message.splitlines()[0] if message else message


def _messages(annotations: list[dict[str, Any]], level: str | None = "failure") -> list[str]:
    return [
        str(note.get("message") or "")
        for note in annotations
        if level is None or note.get("annotation_level") == level
    ]


def failed_steps(job: dict[str, Any]) -> list[str]:
    """Return the names of steps that did not succeed or get skipped."""
    return [
        str(step.get("name"))
        for step in job.get("steps") or []
        if step.get("conclusion") not in {None, "success", "skipped"}
    ]


def runner_loss_conflict(job: dict[str, Any]) -> str | None:
    """Explain why the steps contradict a lost runner, or return ``None``.

    A lost runner can fail at most the step it was running, and no later step can
    run afterwards. Any other failed step is a genuine failure.
    """
    steps = job.get("steps") or []
    failed = [index for index, step in enumerate(steps) if step.get("conclusion") == "failure"]
    if len(failed) > 1:
        return "several steps failed before the runner was lost"
    if failed and any(step.get("conclusion") not in SETTLED for step in steps[failed[0] + 1 :]):
        return f"step {steps[failed[0]].get('name')!r} failed while the runner kept working"
    return None


def classify_job(
    job: dict[str, Any], annotations: list[dict[str, Any]], run_conclusion: str | None
) -> tuple[str, str]:
    """Return ``(kind, reason)`` for one job of a completed release run attempt."""
    conclusion = job.get("conclusion")
    if conclusion not in FAILED:
        return "ok", str(conclusion or job.get("status"))
    if any(USER_CANCELLED.search(message) for message in _messages(annotations, None)):
        return "genuine", CANCELLED_BY_PERSON
    failures = _messages(annotations)
    infrastructure = [m for m in failures if any(p.search(m) for p in INFRASTRUCTURE)]
    other = [m for m in failures if m not in infrastructure and not COMPANION.match(m.strip())]
    if conclusion not in {"failure", "cancelled"}:
        return "genuine", _first_line(other[0]) if other else f"job {conclusion}"
    if other:
        return "genuine", _first_line(other[0])
    if infrastructure:
        conflict = runner_loss_conflict(job)
        return (
            ("genuine", conflict)
            if conflict
            else ("infrastructure", _first_line(infrastructure[0]))
        )
    started = [
        step for step in job.get("steps") or [] if step.get("conclusion") not in {None, "skipped"}
    ]
    # A user cancellation cancels the whole run, so a lone unstarted cancelled job
    # in a failed run is one that no runner ever picked up.
    if (
        conclusion == "cancelled"
        and not started
        and not job.get("runner_name")
        and run_conclusion == "failure"
    ):
        return "infrastructure", "cancelled before any step ran; no runner was assigned"
    return "genuine", f"job {conclusion}"


def missing_artifacts(texts: list[str]) -> set[str] | None:
    """Return artifact names from publication's missing-files message, if it is well formed."""
    names: set[str] = set()
    for text in texts:
        for match in MISSING_FILES.finditer(text):
            listed = match[1].split()
            if not listed or not all(ARTIFACT.fullmatch(name) for name in listed):
                return None
            names.update(listed)
    return names or None


def needs_publish_evidence(job: dict[str, Any]) -> bool:
    """Whether a failed publish job stopped in its upload step, so its log may explain why."""
    return (
        bool(PUBLISH_JOB.match(job.get("name", "")))
        and job.get("conclusion") == "failure"
        and failed_steps(job) == [PUBLISH_STEP]
    )


def publish_excuse(
    job: dict[str, Any],
    annotations: list[dict[str, Any]],
    log: str | None,
    unbuilt: set[str],
) -> str | None:
    """Explain why a failed publish job only lacked files from builds that had no runner.

    ``unbuilt`` holds the names of build jobs classified as runner failures. The job is
    excused only when its upload step alone failed with the missing-files message, and
    every missing artifact belongs to one of those builds.
    """
    match = PUBLISH_JOB.match(job.get("name", ""))
    if not match or not needs_publish_evidence(job):
        return None
    version = match[1]
    names = missing_artifacts(_messages(annotations)) or missing_artifacts([log or ""])
    if not names:
        return None
    for name in names:
        artifact = ARTIFACT.fullmatch(name)
        prefix = f"{BUILD_JOBS[artifact[2]]} v{version}"
        if artifact[1] != version or not any(
            build == prefix or build.startswith(f"{prefix} ") for build in unbuilt
        ):
            return None
    return f"stopped because {', '.join(sorted(names))} had no runner to build them"
