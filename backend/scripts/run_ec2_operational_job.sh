#!/usr/bin/env bash
set -euo pipefail

REGION="${AWS_REGION:-ap-south-1}"
LIVE_CONTAINER="${ALLY_LIVE_CONTAINER:-ally-backend-test}"
NETWORK="${ALLY_DOCKER_NETWORK:-ally-test-net}"
ENV_FILE="${ALLY_ENV_FILE:-/root/ally-backend-test.env}"

IMAGE="$(/usr/bin/docker inspect "$LIVE_CONTAINER" --format '{{.Config.Image}}')"

publish_single_metric() {
  local metric_name="$1"
  local metric_value="$2"

  /usr/bin/aws cloudwatch put-metric-data \
    --region "$REGION" \
    --namespace "GoXL/Ally" \
    --metric-name "$metric_name" \
    --value "$metric_value" \
    --unit Count
}

case "${1:-}" in

  discovery-reminders)
    /usr/bin/docker run --rm \
      --network "$NETWORK" \
      --env-file "$ENV_FILE" \
      "$IMAGE" \
      python -m app.jobs.discovery_reminders

    publish_single_metric TaskReminderHeartbeat 1
    ;;

  notification-sweep)
    /usr/bin/docker run --rm \
      --network "$NETWORK" \
      --env-file "$ENV_FILE" \
      "$IMAGE" \
      python -m app.jobs.notification_sweep
    ;;

  account-deletion)
    # The endpoint deliberately returns HTTP 200 even when one founder's
    # erasure fails, because one founder must not stop the rest of the sweep.
    # Capture that response so operational monitoring can distinguish
    # "the sweep ran" from "every due founder was successfully erased".
    response="$(
      /usr/bin/docker run --rm \
        --network "$NETWORK" \
        --env-file "$ENV_FILE" \
        "$IMAGE" \
        python -c "import os,urllib.request; req=urllib.request.Request('https://api.goxlally.ai/api/v1/internal/jobs/process-deletions',method='POST',headers={'X-Internal-Secret':os.environ['INTERNAL_JOBS_SECRET']}); print(urllib.request.urlopen(req,timeout=30).read().decode())"
    )"

    # Preserve the existing journal output for operators without exposing the
    # internal secret (the response never contains it).
    printf '%s\n' "$response"

    failed_count="$(
      printf '%s' "$response" |
        /usr/bin/jq -er '
          (.failed_count // error("missing failed_count")) as $n
          | if (($n | type) == "number")
               and ($n >= 0)
               and ($n == ($n | floor))
            then $n
            else error("invalid failed_count")
            end
        '
    )"

    # Publish heartbeat + failure count in one request when a founder failed.
    # If parsing or metric publication fails, set -e makes the systemd service
    # fail instead of silently reporting a healthy sweep.
    if [ "$failed_count" -gt 0 ]; then
      metric_data="$(
        /usr/bin/jq -nc --argjson failed "$failed_count" '
          [
            {MetricName:"DeletionSweepCompleted",Value:1,Unit:"Count"},
            {MetricName:"DeletionSweepFailed",Value:$failed,Unit:"Count"}
          ]
        '
      )"

      /usr/bin/aws cloudwatch put-metric-data \
        --region "$REGION" \
        --namespace "GoXL/Ally" \
        --metric-data "$metric_data"
    else
      publish_single_metric DeletionSweepCompleted 1
    fi
    ;;

  # One-off repair, kept here rather than run by hand over SSH so it goes
  # through the same whitelist and the same audited path as everything else.
  # Two entries, not one flag: the dry run has to be the easy thing to reach,
  # and `-apply` has to be typed deliberately.
  backfill-profile-completed-dryrun)
    /usr/bin/docker run --rm \
      --network "$NETWORK" \
      --env-file "$ENV_FILE" \
      "$IMAGE" \
      python -m scripts.backfill_profile_completed
    ;;

  backfill-profile-completed-apply)
    /usr/bin/docker run --rm \
      --network "$NETWORK" \
      --env-file "$ENV_FILE" \
      "$IMAGE" \
      python -m scripts.backfill_profile_completed --confirm-writes
    ;;

  *)
    echo "Usage: $0 {discovery-reminders|notification-sweep|account-deletion|\
backfill-profile-completed-dryrun|backfill-profile-completed-apply}" >&2
    exit 2
    ;;
esac
