"""The EC2 runtime deploy script cleans up after itself and exits honestly.

scripts/deploy_ec2_runtime.sh writes the live container's whole environment --
DATABASE_URL, SECRET_KEY, every API key -- to a temp file so the replacement
container starts with the same config, and removes it in an EXIT trap.

Both halves of that broke at once on 2026-10-12, because the variable and its
trap were a `local` inside the deploy function and an EXIT trap runs after the
function has returned:

    EC2 runtime deployment completed successfully.
    deploy_ec2_runtime.sh: line 1: env_file: unbound variable
    EXIT CODE: 1

The deploy had worked. GitHub Actions reported failure, and the secrets file
stayed in /tmp on the production host -- one more on every deploy.

These run the REAL script against stubbed docker/aws/curl rather than asserting
on its text, because what matters is the exit status and whether the file is
gone, and neither is visible by reading.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from app.core.paths import BACKEND_DIR

SCRIPT = BACKEND_DIR / "scripts" / "deploy_ec2_runtime.sh"

IMAGE = "123.dkr.ecr.ap-south-1.amazonaws.com/ally:abc"
CONTAINER = "ally-backend-test"

_DOCKER_STUB = """#!/usr/bin/env bash
# A stateful docker stub. It has to be: deploy_runtime ends by calling
# verify_runtime, which compares the RUNNING container's image against the one
# being deployed -- so the answer must change after the cutover, exactly as the
# real docker's would. A stateless stub either fails verification (and the
# happy path is never tested) or passes it before the cutover (and the test
# proves nothing).
STATE="$STUB_STATE/configured_image"
[[ -f "$STATE" ]] || echo "some/previous:image" > "$STATE"

case "$1" in
  image)   echo sha256:deadbeef ;;          # docker image inspect -f '{{.Id}}'
  inspect)
    case "$*" in
      *"{{len .Mounts}}"*)   echo 0 ;;
      *NetworkMode*)         echo bridge ;;
      *RestartPolicy*)       echo always ;;
      *"{{.Config.Image}}"*) cat "$STATE" ;;
      *"{{.Image}}"*)        [[ "$(cat "$STATE")" == "$STUB_IMAGE" ]] \\
                               && echo sha256:deadbeef || echo sha256:cafebabe ;;
      *".Config.Env"*)       printf 'DATABASE_URL=postgres://secret\\nSECRET_KEY=hunter2\\n' ;;
      *) exit 0 ;;
    esac ;;
  port)    echo "0.0.0.0:8000" ;;
  run)
    # Only the real production container counts -- the boot-test candidate
    # runs under a different name and must not flip the state.
    for arg in "$@"; do
      [[ "$arg" == "$STUB_CONTAINER" ]] && echo "$STUB_IMAGE" > "$STATE"
    done
    echo fakecontainer ;;
  # Drains stdin. The script pipes `aws ecr get-login-password` into this, and
  # a stub that exits without reading kills the writer with SIGPIPE -- which
  # `set -o pipefail` then turns into a 141 that has nothing to do with what
  # is being tested. Racy rather than reliable, which is worse than failing.
  login)   cat >/dev/null; exit 0 ;;
  *)       cat >/dev/null 2>&1 || true; exit 0 ;;
esac
"""


@pytest.fixture
def harness(tmp_path):
    """The real script, with its state dir redirected and docker/aws/curl stubbed."""
    if shutil.which("bash") is None:  # pragma: no cover
        pytest.skip("bash not available")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(_DOCKER_STUB)
    (bin_dir / "aws").write_text("#!/usr/bin/env bash\necho fake-password\n")
    (bin_dir / "curl").write_text("#!/usr/bin/env bash\nexit 0\n")
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)

    state = tmp_path / "state"
    script = tmp_path / "deploy.sh"
    script.write_text(
        SCRIPT.read_text(encoding="utf-8").replace(
            'STATE_DIR="/var/lib/ally-deploy"', f'STATE_DIR="{state}"'
        )
    )
    script.chmod(0o755)

    # TMPDIR of its own so the assertion below sees only this run's files.
    env_dir = tmp_path / "tmp"
    env_dir.mkdir()
    stub_state = tmp_path / "stub-state"
    stub_state.mkdir()

    def run(*args):
        env = dict(os.environ)
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
        env["TMPDIR"] = str(env_dir)
        env["STUB_STATE"] = str(stub_state)
        env["STUB_IMAGE"] = IMAGE
        env["STUB_CONTAINER"] = CONTAINER
        return subprocess.run([str(script), *args], capture_output=True,
                              text=True, env=env, timeout=60)

    run.leftovers = lambda: sorted(Path("/tmp").glob("ally-backend-env.*"))
    return run


def test_a_successful_deploy_exits_zero(harness):
    """A deploy that worked must not report failure. A red run that was
    actually fine is the worst outcome available: it trains everyone to ignore
    the next red run, which will not be fine."""
    before = set(harness.leftovers())
    result = harness("deploy", IMAGE, CONTAINER)

    assert "completed successfully" in result.stdout
    assert "unbound variable" not in result.stderr
    assert result.returncode == 0, result.stderr
    assert set(harness.leftovers()) == before


def test_the_environment_file_is_removed(harness, tmp_path):
    """It holds every production secret the container runs with. chmod 600
    limits who can read it; only deleting it ends the exposure."""
    harness("deploy", IMAGE, CONTAINER)

    leftover = list((tmp_path / "tmp").glob("ally-backend-env.*"))
    assert leftover == [], f"secrets file left behind: {leftover}"


def test_a_path_that_never_writes_one_still_exits_cleanly(harness):
    """Rollback and every preflight exit skip the temp file entirely, so the
    trap fires with nothing to remove. Under `set -u` an unguarded expansion
    would fail there too -- turning a clean refusal into a crash."""
    result = harness("nonsense-action", "", CONTAINER)

    assert "unbound variable" not in result.stderr
    assert result.returncode == 2, result.stderr   # the usage branch
