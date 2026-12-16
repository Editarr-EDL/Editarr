"""Classify real release-run failures before automatically re-running them."""

import copy
import json
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from scripts import release_retry
from scripts.release_retry import assess, process

FIXTURES = Path(__file__).parent / "fixtures/release_retry"
REPOSITORY = "Editarr-EDL/Editarr"
# The incident's publish job explains the missing macOS files only in its log.
LOGS = {153423991502: (FIXTURES / "runner-not-acquired-publish.log").read_text()}


def load(name):
    """Return ``(run, jobs, annotations)`` captured from a real Editarr release run."""
    data = json.loads((FIXTURES / f"{name}.json").read_text())
    annotations = {int(job_id): notes for job_id, notes in data["annotations"].items()}
    return data["run"], data["jobs"], annotations


def completed_at(run):
    return datetime.fromisoformat(run["updated_at"].replace("Z", "+00:00"))


def later(run, minutes):
    return completed_at(run) + timedelta(minutes=minutes)


def test_unacquired_macos_runner_is_retried_after_backoff():
    run, jobs, annotations = load("runner-not-acquired")
    soon = assess(run, jobs, annotations, REPOSITORY, later(run, 1), LOGS)
    assert soon.action == "wait"
    assert soon.wait_seconds == pytest.approx(4 * 60)
    ready = assess(run, jobs, annotations, REPOSITORY, later(run, 5), LOGS)
    assert ready.action == "rerun"
    kinds = {verdict.job: verdict.kind for verdict in ready.verdicts if verdict.kind != "ok"}
    assert kinds == {
        "Build macOS v0.1.27": "infrastructure",
        "Verify release files v0.1.27": "downstream",
    }


def test_unstarted_cancelled_job_counts_as_runner_failure_without_annotation():
    run, jobs, _ = load("runner-not-acquired")
    assert assess(run, jobs, {}, REPOSITORY, later(run, 5), LOGS).action == "rerun"
    run["conclusion"] = "cancelled"
    assert assess(run, jobs, {}, REPOSITORY, later(run, 5), LOGS).action == "skip"


def test_genuine_build_failures_are_never_retried():
    run, jobs, annotations = load("build-failure")
    # This failed macOS build also carries GitHub's capacity notice, which is not a cause.
    assert any("capacity" in note["message"] for note in annotations[151359105171])
    result = assess(run, jobs, annotations, REPOSITORY, later(run, 60), LOGS)
    assert result.action == "skip"
    assert "Build macOS v0.1.25" in result.reason
    assert {v.kind for v in result.verdicts if v.kind != "ok"} == {"genuine"}


def test_genuine_failure_alongside_runner_failure_is_not_retried():
    run, jobs, annotations = load("runner-not-acquired")
    linux = next(job for job in jobs if job["name"].startswith("Build Linux"))
    linux["conclusion"] = "failure"
    annotations[linux["id"]] = [
        {"annotation_level": "failure", "message": "Process completed with exit code 2."}
    ]
    assert assess(run, jobs, annotations, REPOSITORY, later(run, 60), LOGS).action == "skip"


@pytest.mark.parametrize(
    "message",
    [
        "The self-hosted runner: GitHub Actions 12 lost communication with the server.",
        "The runner has received a shutdown signal. This can happen when the runner service "
        "is stopped, or a manually started runner is canceled.",
    ],
)
def test_lost_runner_during_a_started_job_is_retried(message):
    run, jobs, annotations = load("runner-not-acquired")
    windows = next(job for job in jobs if job["name"].startswith("Build Windows"))
    windows["conclusion"] = "failure"
    annotations[windows["id"]] = [{"annotation_level": "failure", "message": message}]
    assert assess(run, jobs, annotations, REPOSITORY, later(run, 5), LOGS).action == "rerun"


def test_publish_failure_is_only_excused_for_a_version_that_was_not_built():
    run, jobs, annotations = load("runner-not-acquired")
    publish = next(job for job in jobs if job["name"].startswith("Verify release files"))
    publish["name"] = "Verify release files v0.1.26"
    assert assess(run, jobs, annotations, REPOSITORY, later(run, 5), LOGS).action == "skip"


def test_cancelled_publish_job_is_never_excused():
    run, jobs, annotations = load("runner-not-acquired")
    publish = next(job for job in jobs if job["name"].startswith("Verify release files"))
    publish["conclusion"] = "cancelled"
    annotations[publish["id"]] = []
    run["conclusion"] = "cancelled"
    assert assess(run, jobs, annotations, REPOSITORY, later(run, 5), LOGS).action == "skip"


def test_run_cancelled_by_a_person_is_never_retried():
    run, jobs, annotations = load("runner-not-acquired")
    linux = next(job for job in jobs if job["name"].startswith("Build Linux"))
    linux["conclusion"] = "cancelled"
    annotations[linux["id"]] = [
        {"annotation_level": "failure", "message": "The run was canceled by @someone."},
        {"annotation_level": "failure", "message": "The operation was canceled."},
    ]
    run["conclusion"] = "cancelled"
    result = assess(run, jobs, annotations, REPOSITORY, later(run, 5), LOGS)
    assert (result.action, result.reason) == ("skip", "run was cancelled by a person")


def test_retries_are_bounded():
    run, jobs, annotations = load("runner-not-acquired")
    for attempt, minutes in enumerate(release_retry.BACKOFF_MINUTES, start=1):
        run["run_attempt"] = attempt
        assert (
            assess(run, jobs, annotations, REPOSITORY, later(run, minutes - 1), LOGS).action
            == "wait"
        )
        assert (
            assess(run, jobs, annotations, REPOSITORY, later(run, minutes), LOGS).action == "rerun"
        )
    run["run_attempt"] = release_retry.MAX_ATTEMPTS
    assert assess(run, jobs, annotations, REPOSITORY, later(run, 600), LOGS).action == "exhausted"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("event", "workflow_dispatch"),
        ("head_branch", "feature"),
        ("head_repository", {"full_name": "someone/fork"}),
        ("path", ".github/workflows/other.yml"),
        ("status", "in_progress"),
        ("conclusion", "success"),
    ],
)
def test_only_completed_main_push_release_runs_are_eligible(field, value):
    run, jobs, annotations = load("runner-not-acquired")
    run[field] = value
    assert assess(run, jobs, annotations, REPOSITORY, later(run, 60), LOGS).action == "skip"


class FakeGitHub:
    """Serve fixture data through the client interface and record re-runs."""

    def __init__(self, fixture):
        self.repository = REPOSITORY
        self.current, self.job_list, self.notes = load(fixture)
        self.reruns = []
        self.fail_rerun = False
        self.logs_read = []
        # Simulates another check finishing a re-run while this one fetches details.
        self.on_jobs = lambda: None

    def run(self, run_id):
        return copy.deepcopy(self.current)

    def jobs(self, run_id, attempt):
        self.on_jobs()
        return copy.deepcopy(self.job_list)

    def annotations(self, job_id):
        return self.notes.get(job_id, [])

    def log(self, job_id):
        self.logs_read.append(job_id)
        return LOGS.get(job_id)

    def rerun_failed(self, run_id):
        if self.fail_rerun:
            raise subprocess.CalledProcessError(1, ["gh", "run", "rerun"])
        self.reruns.append(run_id)


def test_backoff_never_sleeps_and_leaves_the_rerun_to_a_later_scan():
    client = FakeGitHub("runner-not-acquired")
    _, result = process(client, 1, clock=lambda: later(client.current, 1))
    assert (result.action, client.reruns) == ("wait", [])
    _, result = process(client, 1, clock=lambda: later(client.current, 5))
    assert (result.action, client.reruns) == ("rerun", [1])


@pytest.mark.parametrize(
    "newer",
    [
        # Another check re-ran it and the newer attempt already failed genuinely.
        {"run_attempt": 2, "updated_at": "2026-12-16T14:05:00Z"},
        # The newer attempt reached the attempt limit.
        {"run_attempt": release_retry.MAX_ATTEMPTS, "updated_at": "2026-12-16T16:05:00Z"},
        {"status": "queued"},
        {"updated_at": "2026-12-16T12:50:00Z"},
    ],
)
def test_stale_assessment_never_reruns_a_newer_attempt(newer):
    client = FakeGitHub("runner-not-acquired")
    client.on_jobs = lambda: client.current.update(newer)
    _, result = process(client, 1, clock=lambda: later(client.current, 10))
    assert (result.action, client.reruns) == ("skip", [])
    assert "changed while it was assessed" in result.reason
    assert (result.attempt, result.updated_at) == (1, "2026-12-16T12:38:40Z")


def test_rerun_race_with_another_retry_is_tolerated():
    client = FakeGitHub("runner-not-acquired")
    client.fail_rerun = True
    clock = lambda: later(client.current, 10)  # noqa: E731
    with pytest.raises(subprocess.CalledProcessError):
        process(client, 1, clock=clock)

    def rerun_elsewhere(run_id):
        client.current["status"] = "queued"
        raise subprocess.CalledProcessError(1, ["gh", "run", "rerun"])

    client.rerun_failed = rerun_elsewhere
    _, result = process(client, 1, clock=clock)
    assert "already re-run" in result.reason


def test_retry_workflow_follows_the_release_workflow_name():
    workflows = Path(__file__).parents[1] / ".github/workflows"
    release = (workflows / "release.yml").read_text(encoding="utf-8")
    retry = (workflows / "release-retry.yml").read_text(encoding="utf-8")
    name = re.search(r"^name: (.+)$", release, re.MULTILINE)[1]
    assert f"workflows: [{name}]" in retry
    assert "name: Verify release files v${{ matrix.version }}" in release


def test_dry_run_reports_without_rerunning():
    client = FakeGitHub("runner-not-acquired")
    _, result = process(client, 1, dry_run=True, clock=lambda: later(client.current, 10))
    assert (result.action, client.reruns) == ("rerun", [])
    assert "dry run" in result.reason


def test_scan_reports_only_recently_exhausted_runs(monkeypatch, capsys):
    client = FakeGitHub("runner-not-acquired")
    client.current["run_attempt"] = release_retry.MAX_ATTEMPTS
    client.recent_runs = lambda since: [copy.deepcopy(client.current)]
    monkeypatch.setattr(release_retry, "GitHub", lambda repository: client)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    now = datetime.now(release_retry.timezone.utc)
    client.current["updated_at"] = (now - timedelta(minutes=10)).isoformat()
    assert release_retry.main(["scan"]) == 1
    assert "::error title=Release retries exhausted::" in capsys.readouterr().out
    client.current["updated_at"] = (now - timedelta(hours=3)).isoformat()
    assert release_retry.main(["scan"]) == 0


SCENARIOS = json.loads((FIXTURES / "scenarios.json").read_text())


@pytest.mark.parametrize("name", sorted(SCENARIOS["cases"]))
def test_failure_scenarios(name):
    case = SCENARIOS["cases"][name]
    run, jobs, annotations = load(SCENARIOS["base"])
    job = next(job for job in jobs if job["name"].startswith(case["job"]))
    job.update(case.get("update", {}), steps=case["steps"])
    annotations[job["id"]] = case["annotations"]
    logs = dict(LOGS)
    if "log" in case:
        logs[job["id"]] = case["log"]
    result = assess(run, jobs, annotations, REPOSITORY, later(run, 5), logs)
    verdict = next(verdict for verdict in result.verdicts if verdict.job == job["name"])
    assert (result.action, verdict.kind) == (case["action"], case["kind"]), verdict.reason


def test_incident_publish_job_is_excused_only_by_its_missing_files_log():
    run, jobs, annotations = load("runner-not-acquired")
    assert assess(run, jobs, annotations, REPOSITORY, later(run, 5), {}).action == "skip"
    client = FakeGitHub("runner-not-acquired")
    _, result = process(client, 1, dry_run=True, clock=lambda: later(run, 5))
    assert (result.action, client.logs_read) == ("rerun", [153423991502])
