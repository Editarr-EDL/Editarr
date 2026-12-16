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
import subprocess
import sys
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from scripts.release_failures import (
    CANCELLED_BY_PERSON,
    FAILED,
    PUBLISH_JOB,
    classify_job,
    needs_publish_evidence,
    publish_excuse,
)

RELEASE_WORKFLOW = ".github/workflows/release.yml"
MAX_ATTEMPTS = 4
# Minutes to wait after attempt N completes before starting attempt N + 1.
BACKOFF_MINUTES = (5, 20, 60)
SCAN_HOURS = 24
# Scans report exhaustion for attempts that completed this recently, covering a delayed tick.
SCAN_REPORT_MINUTES = 60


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
    # The attempt these verdicts describe, so a re-run never acts on a newer attempt.
    attempt: int | None = None
    updated_at: str | None = None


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
    logs: dict[int, str] | None = None,
) -> Assessment:
    """Decide whether the run's current attempt should be re-run, and when.

    ``logs`` holds job logs for failed publish jobs whose annotations do not say why
    publication stopped.
    """
    problem = ineligible(run, repository)
    if problem:
        return Assessment("skip", problem)
    verdicts = [
        Verdict(job["name"], *classify_job(job, annotations.get(job["id"], []), run["conclusion"]))
        for job in jobs
    ]
    failed = [verdict for verdict in verdicts if verdict.kind != "ok"]
    if any(verdict.reason == CANCELLED_BY_PERSON for verdict in failed):
        return Assessment("skip", f"run was {CANCELLED_BY_PERSON}", verdicts=verdicts)
    unbuilt = {verdict.job for verdict in failed if verdict.kind == "infrastructure"}
    logs = logs or {}
    for job, verdict in zip(jobs, verdicts, strict=True):
        if verdict.kind != "genuine" or not PUBLISH_JOB.match(verdict.job):
            continue
        excuse = publish_excuse(job, annotations.get(job["id"], []), logs.get(job["id"]), unbuilt)
        if excuse:
            verdict.kind, verdict.reason = "downstream", excuse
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

    def log(self, job_id: int) -> str | None:
        try:
            return subprocess.check_output(
                [
                    "gh",
                    "api",
                    "--allow-escape-sequences",
                    f"repos/{self.repository}/actions/jobs/{job_id}/logs",
                ],
                text=True,
            )
        except subprocess.CalledProcessError:
            return None  # Expired or unavailable logs leave publication unexplained.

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
    logs = {
        job["id"]: client.log(job["id"])
        for job in jobs
        if needs_publish_evidence(job)
        and not any(
            "Missing build artifacts:" in str(n.get("message")) for n in annotations[job["id"]]
        )
    }
    assessment = assess(run, jobs, annotations, client.repository, now, logs)
    assessment.attempt, assessment.updated_at = run["run_attempt"], run.get("updated_at")
    return assessment


def attempt_changed(assessment: Assessment, latest: dict[str, Any]) -> str | None:
    """Explain how the run moved on since it was assessed, or return ``None``."""
    if latest.get("status") != "completed":
        return f"run is now {latest.get('status')}"
    if latest.get("run_attempt") != assessment.attempt:
        return f"run is now on attempt {latest.get('run_attempt')}"
    if latest.get("updated_at") != assessment.updated_at:
        return "run was updated"
    return None


def process(
    client: GitHub,
    run_id: int,
    *,
    dry_run: bool = False,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> tuple[dict[str, Any], Assessment]:
    """Assess one run and re-run its failed jobs when allowed.

    Nothing sleeps here: a run still inside its backoff delay is left for a later scan.
    The run is fetched again right before re-running, and the re-run happens only if
    the assessed attempt is still the run's current, unchanged attempt.
    """
    run = client.run(run_id)
    assessment = evaluate(client, run, clock())
    if assessment.action != "rerun":
        return run, assessment
    if dry_run:
        assessment.reason += " (dry run: not re-run)"
        return run, assessment
    if change := attempt_changed(assessment, client.run(run_id)):
        assessment.action = "skip"
        assessment.reason = (
            f"attempt {assessment.attempt} changed while it was assessed ({change}); "
            "a later check assesses the current attempt"
        )
        return run, assessment
    try:
        client.rerun_failed(run_id)
    except subprocess.CalledProcessError:
        if not attempt_changed(assessment, client.run(run_id)):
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
            minutes = round(assessment.wait_seconds / 60)
            lines += [f"Eligible in {minutes} minutes; a scheduled scan re-runs it then.", ""]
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
    scan = commands.add_parser("scan", help="assess recent failed release runs on main")
    scan.add_argument("--hours", type=float, default=SCAN_HOURS)
    for command in (single, scan):
        command.add_argument("--dry-run", action="store_true", help="assess without re-running")
    args = parser.parse_args(argv)
    client = GitHub(os.environ["GITHUB_REPOSITORY"])
    if args.command == "run":
        results = [process(client, args.run_id, dry_run=args.dry_run)]
    else:
        since = datetime.now(timezone.utc) - timedelta(hours=args.hours)
        results = [
            process(client, run["id"], dry_run=args.dry_run)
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
