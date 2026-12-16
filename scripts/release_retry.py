"""Re-run Editarr release jobs that failed only because GitHub's runner infrastructure did.

The retry workflow calls this module for one completed release run (``run``) or for recent
release runs on main (``scan``). A run is re-run with ``gh run rerun --failed`` only when
every failed or cancelled job was an infrastructure failure, so real build, test, and
publication failures are never retried.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

RELEASE_WORKFLOW = ".github/workflows/release.yml"
MAX_ATTEMPTS = 4
# Minutes to wait after attempt N completes before starting attempt N + 1.
BACKOFF_MINUTES = (5, 20, 60)
SCAN_HOURS = 24
# Scans report exhaustion for attempts that completed this recently, covering a delayed tick.
SCAN_REPORT_MINUTES = 60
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
USER_CANCELLED = re.compile(r"\bcancel+ed by\b", re.IGNORECASE)
CANCELLED_BY_PERSON = "cancelled by a person"
PUBLISH_JOB = re.compile(r"^Verify release files v(\d+\.\d+\.\d+)$")
VERSION = re.compile(r"\bv(\d+\.\d+\.\d+)\b")


@dataclass
class Verdict:
    job: str
    kind: str  # ok, infrastructure, downstream, or genuine
    reason: str


@dataclass
class Assessment:
    action: str  # rerun, wait, skip, or exhausted
    reason: str
    wait_seconds: float = 0
    verdicts: list[Verdict] = field(default_factory=list)


def classify_job(
    job: dict[str, Any], annotations: list[dict[str, Any]], run_conclusion: str | None
) -> tuple[str, str]:
    """Return ``(kind, reason)`` for one job of a completed release run attempt."""
    conclusion = job.get("conclusion")
    if conclusion not in FAILED:
        return "ok", str(conclusion or job.get("status"))
    if any(USER_CANCELLED.search(str(note.get("message") or "")) for note in annotations):
        return "genuine", CANCELLED_BY_PERSON
    failures = [
        str(note.get("message") or "")
        for note in annotations
        if note.get("annotation_level") == "failure"
    ]
    for message in failures:
        if any(pattern.search(message) for pattern in INFRASTRUCTURE):
            return "infrastructure", message.splitlines()[0]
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
    return "genuine", failures[0].splitlines()[0] if failures else f"job {conclusion}"


def ineligible(run: dict[str, Any], repository: str) -> str | None:
    """Explain why a run must not be retried, or return ``None`` for a main release run."""
    if run.get("path") != RELEASE_WORKFLOW:
        return f"not a {RELEASE_WORKFLOW} run"
    if run.get("event") != "push" or run.get("head_branch") != "main":
        return "not a push to main"
    if (run.get("head_repository") or {}).get("full_name") != repository:
        return "not from this repository"
    if run.get("status") != "completed":
        return f"run is {run.get('status')}"
    if run.get("conclusion") not in {"failure", "cancelled"}:
        return f"run concluded {run.get('conclusion')}"
    return None


def completed_at(run: dict[str, Any]) -> datetime:
    """Return when the run's latest attempt completed, from its ``updated_at`` time."""
    return datetime.fromisoformat(run["updated_at"].replace("Z", "+00:00"))


def assess(
    run: dict[str, Any],
    jobs: list[dict[str, Any]],
    annotations: dict[int, list[dict[str, Any]]],
    repository: str,
    now: datetime,
) -> Assessment:
    """Decide whether the run's current attempt should be re-run, and when."""
    problem = ineligible(run, repository)
    if problem:
        return Assessment("skip", problem)
    verdicts = [
        Verdict(job["name"], *classify_job(job, annotations.get(job["id"], []), run["conclusion"]))
        for job in jobs
    ]
    failed = [verdict for verdict in verdicts if verdict.kind != "ok"]
    unbuilt = {
        match[1]
        for verdict in failed
        if verdict.kind == "infrastructure" and (match := VERSION.search(verdict.job))
    }
    if any(verdict.reason == CANCELLED_BY_PERSON for verdict in failed):
        return Assessment("skip", f"run was {CANCELLED_BY_PERSON}", verdicts=verdicts)
    conclusions = {job["name"]: job.get("conclusion") for job in jobs}
    for verdict in failed:
        match = PUBLISH_JOB.match(verdict.job)
        # Publication always fails when a build of its version produced no files. A
        # cancelled publish job was stopped by someone or something else, so never excuse it.
        if (
            verdict.kind == "genuine"
            and match
            and match[1] in unbuilt
            and conclusions.get(verdict.job) == "failure"
        ):
            verdict.kind = "downstream"
            verdict.reason = f"needs the v{match[1]} build files that were never produced"
    if not failed:
        return Assessment("skip", "no failed jobs", verdicts=verdicts)
    genuine = [verdict.job for verdict in failed if verdict.kind == "genuine"]
    if genuine:
        return Assessment(
            "skip", f"not retried: genuine failure in {', '.join(genuine)}", verdicts=verdicts
        )
    attempt = int(run["run_attempt"])
    if attempt >= MAX_ATTEMPTS:
        return Assessment(
            "exhausted",
            f"runner failures persisted through {attempt} attempts; re-run failed jobs manually",
            verdicts=verdicts,
        )
    ready = completed_at(run) + timedelta(minutes=BACKOFF_MINUTES[attempt - 1])
    wait = max(0.0, (ready - now).total_seconds())
    action = "wait" if wait else "rerun"
    reason = f"infrastructure failure; attempt {attempt + 1} of {MAX_ATTEMPTS}"
    return Assessment(action, reason, wait, verdicts)


class GitHub:
    """Minimal ``gh`` CLI client for one repository."""

    def __init__(self, repository: str):
        self.repository = repository

    def _api(self, path: str, *jq: str) -> str:
        command = ["gh", "api", f"repos/{self.repository}/{path}"]
        if jq:
            command += ["--paginate", "--jq", *jq]
        return subprocess.check_output(command, text=True)

    def run(self, run_id: int) -> dict[str, Any]:
        return json.loads(self._api(f"actions/runs/{run_id}"))

    def jobs(self, run_id: int, attempt: int) -> list[dict[str, Any]]:
        output = self._api(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", ".jobs[]")
        return [json.loads(line) for line in output.splitlines() if line]

    def annotations(self, job_id: int) -> list[dict[str, Any]]:
        output = self._api(f"check-runs/{job_id}/annotations?per_page=100", ".[]")
        return [json.loads(line) for line in output.splitlines() if line]

    def recent_runs(self, since: datetime) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode(
            {
                "event": "push",
                "branch": "main",
                "status": "completed",
                "created": f">={since.strftime('%Y-%m-%dT%H:%M:%SZ')}",
                "per_page": 100,
            }
        )
        output = self._api(f"actions/workflows/release.yml/runs?{query}", ".workflow_runs[]")
        return [json.loads(line) for line in output.splitlines() if line]

    def rerun_failed(self, run_id: int) -> None:
        subprocess.run(
            ["gh", "run", "rerun", str(run_id), "--failed", "--repo", self.repository], check=True
        )


def evaluate(client: GitHub, run: dict[str, Any], now: datetime) -> Assessment:
    """Fetch the jobs and failure annotations of the run's latest attempt and assess them."""
    if ineligible(run, client.repository):
        return assess(run, [], {}, client.repository, now)
    jobs = client.jobs(run["id"], run["run_attempt"])
    annotations = {
        job["id"]: client.annotations(job["id"]) for job in jobs if job.get("conclusion") in FAILED
    }
    return assess(run, jobs, annotations, client.repository, now)


def process(
    client: GitHub,
    run_id: int,
    *,
    wait: bool,
    dry_run: bool = False,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> tuple[dict[str, Any], Assessment]:
    """Assess one run and re-run its failed jobs when allowed, waiting for backoff if asked."""
    run = client.run(run_id)
    assessment = evaluate(client, run, clock())
    if assessment.action == "wait" and wait:
        sleep(assessment.wait_seconds)
        run = client.run(run_id)
        assessment = evaluate(client, run, clock())
    if assessment.action == "rerun" and dry_run:
        assessment.reason += " (dry run: not re-run)"
    elif assessment.action == "rerun":
        try:
            client.rerun_failed(run_id)
        except subprocess.CalledProcessError:
            latest = client.run(run_id)
            if latest.get("status") == "completed" and latest["run_attempt"] == run["run_attempt"]:
                raise
            assessment.reason += " (already re-run elsewhere)"
    return run, assessment


def summary(results: list[tuple[dict[str, Any], Assessment]]) -> str:
    lines = ["## Editarr release retry", ""]
    if not results:
        lines.append("No failed release runs on main to assess.")
    for run, assessment in results:
        lines += [
            f"### [Run {run['id']}]({run.get('html_url', '')}) attempt {run.get('run_attempt')}",
            "",
            f"**{assessment.action}**: {assessment.reason}",
            "",
        ]
        if assessment.action == "wait":
            lines += [f"Eligible in {round(assessment.wait_seconds / 60)} minutes.", ""]
        failed = [verdict for verdict in assessment.verdicts if verdict.kind != "ok"]
        if failed:
            lines += ["| Job | Classification | Evidence |", "| --- | --- | --- |"]
            lines += [f"| {v.job} | {v.kind} | {v.reason.replace('|', '/')} |" for v in failed]
            lines.append("")
    if any(assessment.action == "exhausted" for _, assessment in results):
        lines.append("Recover manually with `gh run rerun <run id> --failed` once runners recover.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    single = commands.add_parser("run", help="assess one completed release run")
    single.add_argument("run_id", type=int)
    single.add_argument("--wait", action="store_true", help="sleep through the backoff delay")
    scan = commands.add_parser("scan", help="assess recent failed release runs on main")
    scan.add_argument("--hours", type=float, default=SCAN_HOURS)
    for command in (single, scan):
        command.add_argument("--dry-run", action="store_true", help="assess without re-running")
    args = parser.parse_args(argv)
    client = GitHub(os.environ["GITHUB_REPOSITORY"])
    if args.command == "run":
        results = [process(client, args.run_id, wait=args.wait, dry_run=args.dry_run)]
    else:
        since = datetime.now(timezone.utc) - timedelta(hours=args.hours)
        results = [
            process(client, run["id"], wait=False, dry_run=args.dry_run)
            for run in client.recent_runs(since)
            if run.get("conclusion") in {"failure", "cancelled"}
        ]
    report = summary(results)
    print(report)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(report)
    exhausted = [run for run, assessment in results if assessment.action == "exhausted"]
    if args.command == "scan":
        # Scans revisit the same runs every tick, so only report recently completed attempts.
        # Attempts re-run with GITHUB_TOKEN may not start a workflow_run check of their own.
        recent = datetime.now(timezone.utc) - timedelta(minutes=SCAN_REPORT_MINUTES)
        exhausted = [run for run in exhausted if completed_at(run) >= recent]
    if not exhausted:
        return 0
    run = exhausted[0]
    print(
        f"::error title=Release retries exhausted::Run {run['id']} still has runner failures "
        f"after {run['run_attempt']} attempts. Re-run its failed jobs manually."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
