#!/usr/bin/env bash
#
# Run one deployment job on the production EC2 host over SSM, and make its
# result this GitHub step's result.
#
# WHY A SCRIPT AND NOT YAML. There are nine of these calls. Inlining the
# send/poll/verify dance nine times would be ~400 lines of YAML in which one
# copy quietly differs from the others -- and the one that differs would be
# the one that stops failing the build. One file, nine one-line callers.
#
# WHAT "FAILED" MEANS HERE. Both of:
#   * SSM reports Status=Success, and
#   * the remote command exited 0.
# SSM already marks a non-zero exit as Failed, so the ExitCode check is
# belt-and-braces -- but this is the gate in front of production migrations,
# and "we also checked the number" is worth two lines.
#
# Usage: ssm_run_job.sh <job-name> <candidate-image> [execution-timeout-seconds]
#
# Requires in the environment: AWS_REGION, EC2_INSTANCE_ID.

set -euo pipefail

JOB="${1:?job name required}"
IMAGE="${2:?candidate image required}"
EXEC_TIMEOUT="${3:-3600}"

: "${AWS_REGION:?}"
: "${EC2_INSTANCE_ID:?}"

REMOTE_PATH="/usr/local/sbin/ally-run-deploy-job"
SCRIPT_B64="$(base64 -w0 backend/scripts/run_ec2_deploy_job.sh)"

# Installed fresh every call, from the commit being deployed: the host never
# holds a stale copy of the job definitions, and the whitelist that runs is
# the one that was reviewed in this PR.
REMOTE_COMMAND="echo '$SCRIPT_B64' | base64 -d | sudo tee $REMOTE_PATH >/dev/null \
&& sudo chmod 700 $REMOTE_PATH \
&& sudo AWS_REGION='$AWS_REGION' $REMOTE_PATH '$JOB' '$IMAGE'"

PARAMS="$(jq -nc --arg c "$REMOTE_COMMAND" --arg t "$EXEC_TIMEOUT" \
    '{commands:[$c], executionTimeout:[$t]}')"

echo "::group::EC2 job '$JOB'"
echo "image           : $IMAGE"
echo "execution limit : ${EXEC_TIMEOUT}s"

COMMAND_ID="$(aws ssm send-command \
    --instance-ids "$EC2_INSTANCE_ID" \
    --document-name "AWS-RunShellScript" \
    --comment "Ally deploy job: $JOB" \
    --parameters "$PARAMS" \
    --query 'Command.CommandId' \
    --output text)"

echo "ssm command id  : $COMMAND_ID"
echo "::endgroup::"

# Poll a little past the remote limit, so a job SSM itself killed is reported
# as the failure it is rather than as our own impatience.
DEADLINE=$(( $(date +%s) + EXEC_TIMEOUT + 300 ))

while :; do
    STATUS="$(aws ssm get-command-invocation \
        --command-id "$COMMAND_ID" \
        --instance-id "$EC2_INSTANCE_ID" \
        --query 'Status' --output text 2>/dev/null || echo Pending)"

    case "$STATUS" in
        Success)
            CODE="$(aws ssm get-command-invocation \
                --command-id "$COMMAND_ID" --instance-id "$EC2_INSTANCE_ID" \
                --query 'ResponseCode' --output text)"
            aws ssm get-command-invocation \
                --command-id "$COMMAND_ID" --instance-id "$EC2_INSTANCE_ID" \
                --query 'StandardOutputContent' --output text
            if [ "$CODE" != "0" ]; then
                echo "::error::EC2 job '$JOB' reported Success but exit code $CODE"
                exit 1
            fi
            echo "EC2 job '$JOB' succeeded (exit 0)."
            exit 0
            ;;
        Failed|Cancelled|TimedOut)
            echo "::error::EC2 job '$JOB' finished with status $STATUS"
            echo "--- stdout ---"
            aws ssm get-command-invocation \
                --command-id "$COMMAND_ID" --instance-id "$EC2_INSTANCE_ID" \
                --query 'StandardOutputContent' --output text || true
            echo "--- stderr ---"
            aws ssm get-command-invocation \
                --command-id "$COMMAND_ID" --instance-id "$EC2_INSTANCE_ID" \
                --query 'StandardErrorContent' --output text || true
            exit 1
            ;;
    esac

    if [ "$(date +%s)" -ge "$DEADLINE" ]; then
        # Do NOT just walk away: an abandoned migration or embedding write
        # carrying on unseen is worse than a failed deploy.
        echo "::error::EC2 job '$JOB' exceeded ${EXEC_TIMEOUT}s; cancelling it"
        aws ssm cancel-command --command-id "$COMMAND_ID" \
            --instance-ids "$EC2_INSTANCE_ID" >/dev/null 2>&1 || true
        exit 1
    fi

    sleep 10
done
