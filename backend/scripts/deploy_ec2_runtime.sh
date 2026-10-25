#!/usr/bin/env bash
set -euo pipefail

ACTION="${1:-}"
IMAGE_URI="${2:-}"
CONTAINER_NAME="${3:-ally-backend-test}"
AWS_REGION="${AWS_REGION:-ap-south-1}"
STATE_DIR="/var/lib/ally-deploy"
STATE_FILE="$STATE_DIR/last_rollback"
BASE_ENV_FILE="${ALLY_ENV_FILE:-/root/ally-backend-test.env}"

# The temp file holding the runtime environment while a deploy runs, and the
# trap that removes it however this script ends.
#
# BOTH are script-level, and that is the whole point. They were a `local` inside
# deploy_runtime with the trap set beside them, which fails twice over, because
# an EXIT trap runs AFTER the function has returned and a function-local is out
# of scope by then:
#
#   1. Under `set -u` the trap body itself died -- an unbound variable -- so the
#      script exited 1 after a deploy that had fully succeeded. The 2026-10-12
#      EC2 deploy landed correctly and GitHub Actions reported failure, which
#      is the worst possible pairing: nobody trusts a red run that was actually
#      fine, and nobody notices the next red run that is not.
#
#   2. The file was never deleted. prepare_runtime_env writes DATABASE_URL,
#      SECRET_KEY and every API key into it, and one was left in /tmp on the
#      production host on every single deploy, piling up. chmod 600 limits who
#      can read it; it does not clean it up.
#
# `${ENV_FILE:-}` keeps the trap safe on the paths that never create one at all
# (rollback, and every early exit in deploy_runtime's preflight).
ENV_FILE=""

# The throwaway container a deploy health-checks before touching production,
# and the port it publishes on. Script-level for the same reason ENV_FILE is:
# an EXIT trap cannot see a function-local.
#
# It was only ever removed on the two paths that reach the end of
# deploy_runtime. Anything that kills the script in between -- an SSM execution
# timeout, a cancelled workflow run -- left it behind holding 18000, and every
# later deploy then died on "Bind for 127.0.0.1:18000 failed: port is already
# allocated" with no way out but a human on the box. That is what happened on
# 2026-10-23.
CANDIDATE_PORT=18000
CANDIDATE_NAME=""

cleanup() {
    rm -f "${ENV_FILE:-}"
    if [[ -n "${CANDIDATE_NAME:-}" ]]; then
        docker rm -f "$CANDIDATE_NAME" >/dev/null 2>&1 || true
    fi
}
trap cleanup EXIT

#: Remove whatever is publishing the candidate port, whatever it is called.
#: Removing by NAME is not enough: an orphan from before this cleanup existed,
#: or one left by a deploy that ran under a different CONTAINER_NAME, holds the
#: port under a name this script would never guess. Safe to do bluntly --
#: 18000 belongs to the candidate alone, the live container publishes the
#: configured host port and never this one.
free_candidate_port() {
    local holder
    holder="$(docker ps -q --filter "publish=${CANDIDATE_PORT}" 2>/dev/null || true)"
    if [[ -n "$holder" ]]; then
        echo "Port ${CANDIDATE_PORT} was still held by an earlier candidate; removing it."
        docker rm -f $holder >/dev/null 2>&1 || true
    fi
}

DEPLOY_FLAGS=(
  "ARCHETYPE_LLM=true"
  "ADAPTIVE_QUESTIONS=true"
  "PUBLIC_LAUNCH=true"
  "STAGE_INFERENCE_LLM=true"
  "RECOMMENDATION_FALLBACK_LLM=true"
  "FOUNDER_DNA_READS_LLM=true"
  "ACTION_PLAN_METHODS_LLM=true"
  "ACTION_PLAN_BALANCE_LLM=true"
  # Sign-in is Amazon Cognito (PR #311). Set here, not by hand in the env file,
  # so the backend changes provider in the same merge that ships the Cognito
  # frontend -- the two must move together: a Supabase-token frontend against
  # a Cognito backend (or the reverse) and nobody can sign in. The pool and
  # client are public identifiers and must match frontend/.env.production.
  # Rolling back is reverting this block and redeploying.
  "AUTH_PROVIDER=cognito"
  "COGNITO_REGION=ap-south-1"
  "COGNITO_USER_POOL_ID=ap-south-1_QideRXCEN"
  "COGNITO_CLIENT_ID=31ql28tvmbl66c6lun5fkdn2it"
)

health_wait() {
  local url="$1"
  local attempts="${2:-24}"
  local delay="${3:-5}"

  for ((i=1; i<=attempts; i++)); do
    if curl --fail --silent --show-error "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep "$delay"
  done
  return 1
}

prepare_runtime_env() {
  local output_file="$1"

  if [[ -r "$BASE_ENV_FILE" ]]; then
    cp "$BASE_ENV_FILE" "$output_file"
    echo "Using canonical EC2 production env file."
  else
    echo "Canonical env file unavailable; preserving current live container environment."
    docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$CONTAINER_NAME" > "$output_file"
  fi

  chmod 600 "$output_file"

  local line name value
  for line in "${DEPLOY_FLAGS[@]}"; do
    name="${line%%=*}"
    value="${line#*=}"
    sed -i "/^${name}=/d" "$output_file"
    printf '%s=%s\n' "$name" "$value" >> "$output_file"
  done

  echo "Prepared production environment with deploy-controlled feature flags."
}

verify_runtime() {
  if [[ -z "$IMAGE_URI" ]]; then
    echo "Image URI is required for verification."
    exit 2
  fi

  if ! docker inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    echo "Production container not found: $CONTAINER_NAME"
    exit 1
  fi

  local expected_image_id running_image_id configured_image
  local port_binding host_ip host_port

  expected_image_id="$(docker image inspect -f '{{.Id}}' "$IMAGE_URI" 2>/dev/null || true)"
  running_image_id="$(docker inspect -f '{{.Image}}' "$CONTAINER_NAME")"
  configured_image="$(docker inspect -f '{{.Config.Image}}' "$CONTAINER_NAME")"

  if [[ -z "$expected_image_id" ]]; then
    echo "Expected image is not present locally: $IMAGE_URI"
    exit 1
  fi

  if [[ "$configured_image" != "$IMAGE_URI" ]]; then
    echo "Running container image reference does not match the deployed Git SHA image."
    exit 1
  fi

  if [[ "$running_image_id" != "$expected_image_id" ]]; then
    echo "Running container image ID does not match the expected image ID."
    exit 1
  fi

  if [[ -s "$STATE_DIR/current_image" ]]; then
    local recorded_image
    recorded_image="$(cat "$STATE_DIR/current_image")"
    if [[ "$recorded_image" != "$IMAGE_URI" ]]; then
      echo "Recorded deployed image does not match the expected image."
      exit 1
    fi
  fi

  port_binding="$(docker port "$CONTAINER_NAME" 8000/tcp | head -n 1)"
  if [[ -z "$port_binding" ]]; then
    echo "Could not determine production host binding for container port 8000."
    exit 1
  fi

  host_port="${port_binding##*:}"
  host_ip="${port_binding%:*}"

  if ! health_wait "http://${host_ip}:${host_port}/api/v1/health" 12 5; then
    echo "Production image matches, but local health check failed."
    exit 1
  fi

  echo "Verified production EC2 runtime image: $IMAGE_URI"
}

rollback_runtime() {
  mkdir -p "$STATE_DIR"

  if [[ ! -s "$STATE_FILE" ]]; then
    echo "No EC2 rollback container is recorded."
    exit 1
  fi

  local rollback_name
  rollback_name="$(cat "$STATE_FILE")"

  if ! docker inspect "$rollback_name" >/dev/null 2>&1; then
    echo "Recorded rollback container does not exist: $rollback_name"
    exit 1
  fi

  local port_binding host_ip host_port failed_name
  port_binding="$(docker port "$rollback_name" 8000/tcp | head -n 1)"

  if [[ -z "$port_binding" ]]; then
    echo "Could not determine rollback container host binding."
    exit 1
  fi

  host_port="${port_binding##*:}"
  host_ip="${port_binding%:*}"
  failed_name="${CONTAINER_NAME}-failed-$(date +%s)"

  if docker inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    docker stop "$CONTAINER_NAME" >/dev/null 2>&1 || true
    docker rename "$CONTAINER_NAME" "$failed_name"
  fi

  docker rename "$rollback_name" "$CONTAINER_NAME"
  docker start "$CONTAINER_NAME" >/dev/null

  if ! health_wait "http://${host_ip}:${host_port}/api/v1/health" 24 5; then
    echo "Rollback container started, but local health check failed."
    exit 1
  fi

  docker inspect -f '{{.Config.Image}}' "$CONTAINER_NAME" > "$STATE_DIR/current_image"
  docker inspect -f '{{.Image}}' "$CONTAINER_NAME" > "$STATE_DIR/current_image_id"
  chmod 600 "$STATE_DIR/current_image" "$STATE_DIR/current_image_id"
  rm -f "$STATE_FILE"

  echo "EC2 rollback completed successfully."
}

deploy_runtime() {
  if [[ -z "$IMAGE_URI" ]]; then
    echo "Image URI is required."
    exit 2
  fi

  command -v docker >/dev/null
  command -v aws >/dev/null
  command -v curl >/dev/null

  if ! docker inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    echo "Current production container not found: $CONTAINER_NAME"
    exit 1
  fi

  local mount_count network restart_policy
  local port_binding host_ip host_port registry

  mount_count="$(docker inspect -f '{{len .Mounts}}' "$CONTAINER_NAME")"
  if [[ "$mount_count" != "0" ]]; then
    echo "Refusing automatic deploy because the current container has mounts."
    echo "Mount-aware deployment must be configured first."
    exit 1
  fi

  network="$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$CONTAINER_NAME")"
  restart_policy="$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' "$CONTAINER_NAME")"
  restart_policy="${restart_policy:-no}"

  port_binding="$(docker port "$CONTAINER_NAME" 8000/tcp | head -n 1)"
  if [[ -z "$port_binding" ]]; then
    echo "Could not determine current host binding for container port 8000."
    exit 1
  fi

  host_port="${port_binding##*:}"
  host_ip="${port_binding%:*}"

  ENV_FILE="$(mktemp /tmp/ally-backend-env.XXXXXX)"
  chmod 600 "$ENV_FILE"

  # Secrets and host-specific settings stay on EC2. Prefer the canonical env
  # file, fall back to the current container if necessary, then re-assert
  # non-secret production feature flags on every deploy.
  prepare_runtime_env "$ENV_FILE"

  registry="${IMAGE_URI%%/*}"
  aws ecr get-login-password --region "$AWS_REGION" \
    | docker login --username AWS --password-stdin "$registry" >/dev/null

  docker pull "$IMAGE_URI" >/dev/null

  CANDIDATE_NAME="${CONTAINER_NAME}-candidate"
  docker rm -f "$CANDIDATE_NAME" >/dev/null 2>&1 || true
  free_candidate_port

  docker run -d \
    --name "$CANDIDATE_NAME" \
    --network "$network" \
    --env-file "$ENV_FILE" \
    -p "127.0.0.1:${CANDIDATE_PORT}:8000" \
    "$IMAGE_URI" \
    uvicorn app.main:app --host 0.0.0.0 --port 8000 >/dev/null

  if ! health_wait "http://127.0.0.1:${CANDIDATE_PORT}/api/v1/health" 24 5; then
    echo "Candidate image failed its local health check. Live container was not changed."
    docker logs --tail 100 "$CANDIDATE_NAME" 2>&1 || true
    exit 1                      # the EXIT trap removes the candidate
  fi

  docker rm -f "$CANDIDATE_NAME" >/dev/null 2>&1 || true
  CANDIDATE_NAME=""             # gone deliberately; nothing for the trap to do
  mkdir -p "$STATE_DIR"

  if [[ -s "$STATE_FILE" ]]; then
    local previous_rollback
    previous_rollback="$(cat "$STATE_FILE")"
    if docker inspect "$previous_rollback" >/dev/null 2>&1; then
      docker rm -f "$previous_rollback" >/dev/null 2>&1 || true
    fi
  fi

  local rollback_name
  rollback_name="${CONTAINER_NAME}-rollback-$(date +%s)"

  docker stop "$CONTAINER_NAME" >/dev/null
  docker rename "$CONTAINER_NAME" "$rollback_name"

  if ! docker run -d \
    --name "$CONTAINER_NAME" \
    --restart "$restart_policy" \
    --network "$network" \
    --env-file "$ENV_FILE" \
    -p "${host_ip}:${host_port}:8000" \
    "$IMAGE_URI" \
    uvicorn app.main:app --host 0.0.0.0 --port 8000 >/dev/null; then
    echo "New production container could not start. Restoring previous container."
    docker rename "$rollback_name" "$CONTAINER_NAME"
    docker start "$CONTAINER_NAME" >/dev/null
    exit 1
  fi

  if ! health_wait "http://${host_ip}:${host_port}/api/v1/health" 24 5; then
    echo "New production container failed local health after cutover. Rolling back."
    docker logs --tail 100 "$CONTAINER_NAME" 2>&1 || true
    docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
    docker rename "$rollback_name" "$CONTAINER_NAME"
    docker start "$CONTAINER_NAME" >/dev/null
    health_wait "http://${host_ip}:${host_port}/api/v1/health" 24 5 || true
    exit 1
  fi

  printf '%s\n' "$rollback_name" > "$STATE_FILE"
  printf '%s\n' "$IMAGE_URI" > "$STATE_DIR/current_image"
  docker inspect -f '{{.Image}}' "$CONTAINER_NAME" > "$STATE_DIR/current_image_id"
  chmod 600 "$STATE_FILE" "$STATE_DIR/current_image" "$STATE_DIR/current_image_id"

  # A deploy is not successful merely because /health returns 200. Confirm that
  # the live container is the exact image URI and image ID built for this SHA.
  verify_runtime

  echo "EC2 runtime deployment completed successfully."
}

case "$ACTION" in
  deploy)
    deploy_runtime
    ;;
  verify)
    verify_runtime
    ;;
  rollback)
    rollback_runtime
    ;;
  *)
    echo "Usage: $0 {deploy <image-uri> [container-name]|verify <image-uri> [container-name]|rollback '' [container-name]}"
    exit 2
    ;;
esac
