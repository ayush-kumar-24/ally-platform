"""Every CI job is bounded, and the sweep's HTTP calls are bounded too.

WHY THIS IS A TEST AND NOT A CONVENTION

GitHub's default job timeout is 360 minutes, and it is invisible: a wedged job
reports "still running" for six hours and then fails with nothing useful. Six
of the eight workflows here had no timeout at all.

The worst case was internal-job-sweeps. It holds a concurrency group, so a
single hung run does not lose one sweep -- it stops report reconciliation, task
reminders, notification emails, autopay lifecycle and account deletions for as
long as it hangs. Its six steps were `curl` calls with no time limit, which is
exactly the shape that hangs.

A new workflow, or a new job in an existing one, starts out unbounded again
unless something fails. That is what this file is for.
"""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = sorted((Path(__file__).resolve().parents[2] / ".github/workflows").glob("*.yml"))

#: backend-deploy bounds each step instead of the job -- see the long comment
#: in that file. A job cap tight enough to catch the 4-minute normal case would
#: cut a 100-minute embedding backfill in half, mid-write.
BOUNDED_PER_STEP = {"backend-deploy.yml"}


def _jobs(path: Path):
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("jobs") or {}


def test_the_workflow_directory_was_actually_found():
    """A glob that matches nothing would make every test below vacuously pass."""
    assert len(WORKFLOWS) >= 8, [p.name for p in WORKFLOWS]


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_job_is_bounded(path: Path):
    for name, job in _jobs(path).items():
        job = job or {}
        if "timeout-minutes" in job:
            continue
        if path.name in BOUNDED_PER_STEP:
            steps = job.get("steps") or []
            assert any("timeout-minutes" in (s or {}) for s in steps), (
                f"{path.name}:{name} is exempt from a job timeout but has no "
                f"step timeouts either, so nothing bounds it"
            )
            continue
        pytest.fail(
            f"{path.name}:{name} has no timeout-minutes. Without one it can run "
            f"for GitHub's default 360 minutes before failing."
        )


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_job_can_outlive_a_working_day(path: Path):
    """A bound of 300 minutes is not a bound anyone benefits from. Catches a
    timeout added to satisfy the test above without thinking about the value."""
    for name, job in _jobs(path).items():
        limit = (job or {}).get("timeout-minutes")
        if limit is not None:
            assert limit <= 60, f"{path.name}:{name} allows {limit} minutes"


def test_every_sweep_request_has_a_time_limit():
    """The sweeps are the job where a hang is both most likely and most costly.
    Checked as text because the bound lives in a shell command, not in YAML."""
    path = next(p for p in WORKFLOWS if p.name == "internal-job-sweeps.yml")
    body = path.read_text(encoding="utf-8")
    calls = [ln for ln in body.splitlines() if "curl " in ln and "#" not in ln.split("curl")[0]]
    assert calls, "no curl calls found -- has this workflow been rewritten?"
    for line in calls:
        assert "--max-time" in line, f"unbounded request: {line.strip()}"
        assert "--connect-timeout" in line, f"no connect bound: {line.strip()}"


def test_the_sweep_request_limit_is_above_a_real_reconcile_run():
    """reconcile-reports regenerates up to 25 reports at a live-measured 203s
    each. The limit must be able to catch a hang without ever cutting real
    work, so it is checked from both sides."""
    path = next(p for p in WORKFLOWS if p.name == "internal-job-sweeps.yml")
    body = path.read_text(encoding="utf-8")
    seconds = {int(tok) for line in body.splitlines() if "--max-time" in line
               for tok in [line.split("--max-time")[1].split()[0]]}
    assert seconds, "could not read any --max-time value"
    assert min(seconds) >= 600, f"{min(seconds)}s could cut a legitimate sweep short"
    assert max(seconds) <= 1800, f"{max(seconds)}s is too loose to catch a hang"
