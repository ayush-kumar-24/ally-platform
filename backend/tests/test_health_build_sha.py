"""GET /api/v1/health reports which commit is serving.

Why this is worth a test file of its own: the whole point of the field is to
be trustworthy when something has gone wrong, and the three ways it can
silently stop working are all outside the Python code -- the Dockerfile not
declaring the arg, the deploy workflow not passing it, or the field being
dropped from the response. Each gets an assertion here.

The symptom these guard against, from 2026-10-12: a backend deploy reported
success end to end -- image pushed, migration run, `aws ecs wait
services-stable` passed, /health returning 200 -- while the build actually
serving production traffic was an older one, missing a route merged that
morning. Nothing in the response distinguished the two.
"""

from pathlib import Path

from app.core.config import settings
from app.core.paths import BACKEND_DIR


def test_health_reports_a_build(client):
    body = client.get("/api/v1/health").json()
    assert "build" in body


def test_an_unset_sha_says_unknown_rather_than_guessing(client, monkeypatch):
    """A dev server and a plain local `docker build` leave BUILD_SHA empty.
    Reporting an empty string, or falling back to VERSION, would read as an
    answer -- "unknown" is the honest one."""
    monkeypatch.setattr(settings, "BUILD_SHA", "")
    assert client.get("/api/v1/health").json()["build"] == "unknown"


def test_a_set_sha_is_reported_verbatim(client, monkeypatch):
    monkeypatch.setattr(settings, "BUILD_SHA", "9451f536deadbeef")
    assert client.get("/api/v1/health").json()["build"] == "9451f536deadbeef"


def test_the_dockerfile_declares_the_build_arg():
    """ARG + ENV, or the image is built without ever seeing the value the
    workflow passes and every deploy reports "unknown"."""
    dockerfile = (BACKEND_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "ARG BUILD_SHA" in dockerfile
    assert "ENV BUILD_SHA=$BUILD_SHA" in dockerfile


def test_the_arg_is_declared_after_the_dependency_install():
    """An ARG invalidates every layer built after it, and this one changes on
    every commit. Declared above `pip install`, it would mean a full dependency
    install on every single deploy -- minutes added to each one, for a string."""
    dockerfile = (BACKEND_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert dockerfile.index("pip install") < dockerfile.index("ARG BUILD_SHA")


def test_the_deploy_workflow_passes_the_commit_it_is_deploying():
    """The arg is useless unless the build is given it, and it must be the
    SAME sha the workflow tags the image with -- a build reporting one commit
    while running another is worse than reporting nothing."""
    workflow = (Path(BACKEND_DIR).parent / ".github" / "workflows"
                / "backend-deploy.yml").read_text(encoding="utf-8")
    assert '--build-arg BUILD_SHA="$DEPLOY_SHA"' in workflow
    assert 'IMAGE_URI="$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/$ECR_REPOSITORY:$DEPLOY_SHA"' in workflow
