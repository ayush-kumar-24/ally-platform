#!/usr/bin/env bash
set -euo pipefail

ACTION="${1:-}"
IMAGE_URI="${2:-}"
CONTAINER_NAME="${3:-ally-backend-test}"
AWS_REGION="${AWS_REGION:-ap-south-1}"
STATE_DIR="/var/lib/ally-deploy"
STATE_FILE="$STATE_DIR/last_rollback"

# Holds the live container's environment while we hand it to the new one.
# Declared here, at the top level, and NOT `local` inside deploy_runtime:
# the EXIT trap below runs after that function has already returned, so a
# local would be out of scope by then. Under `set -u` the trap would abort
# on the unbound name before `rm` ever ran, which both reported a healthy
# deploy as a failure and left a file holding every production secret
# sitting in /tmp after each run.
ENV_FILE=""

cleanup() {
  if [[ -n "${ENV_FILE:-}" ]]; then
    rm -f "$ENV_FILE"
  fi
}
trap cleanup EXIT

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

  local mount_count network restart_policy port_binding host_ip host_port registry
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

  # Preserve the live runtime environment without printing secret values.
  docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$CONTAINER_NAME" > "$ENV_FILE"

  registry="${IMAGE_URI%%/*}"
  aws ecr get-login-password --region "$AWS_REGION"     | docker login --username AWS --password-stdin "$registry" >/dev/null

  # Pull and boot-test the exact image before touching the live container.
  docker pull "$IMAGE_URI" >/dev/null

  local candidate_name
  candidate_name="${CONTAINER_NAME}-candidate"
  docker rm -f "$candidate_name" >/dev/null 2>&1 || true

  docker run -d     --name "$candidate_name"     --network "$network"     --env-file "$ENV_FILE"     -p 127.0.0.1:18000:8000     "$IMAGE_URI"     uvicorn app.main:app --host 0.0.0.0 --port 8000 >/dev/null

  if ! health_wait "http://127.0.0.1:18000/api/v1/health" 24 5; then
    echo "Candidate image failed its local health check. Live container was not changed."
    docker logs --tail 100 "$candidate_name" 2>&1 || true
    docker rm -f "$candidate_name" >/dev/null 2>&1 || true
    exit 1
  fi

  docker rm -f "$candidate_name" >/dev/null 2>&1 || true

  mkdir -p "$STATE_DIR"

  # Keep exactly the current live container as the rollback target.
  if [[ -s "$STATE_FILE" ]]; then
    previous_rollback="$(cat "$STATE_FILE")"
    if docker inspect "$previous_rollback" >/dev/null 2>&1; then
      docker rm -f "$previous_rollback" >/dev/null 2>&1 || true
    fi
  fi

  local rollback_name
  rollback_name="${CONTAINER_NAME}-rollback-$(date +%s)"

  docker stop "$CONTAINER_NAME" >/dev/null
  docker rename "$CONTAINER_NAME" "$rollback_name"

  if ! docker run -d       --name "$CONTAINER_NAME"       --restart "$restart_policy"       --network "$network"       --env-file "$ENV_FILE"       -p "${host_ip}:${host_port}:8000"       "$IMAGE_URI"       uvicorn app.main:app --host 0.0.0.0 --port 8000 >/dev/null; then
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
  echo "EC2 runtime deployment completed successfully."
}

case "$ACTION" in
  deploy)
    deploy_runtime
    ;;
  rollback)
    rollback_runtime
    ;;
  *)
    echo "Usage: $0 {deploy <image-uri> [container-name]|rollback '' [container-name]}"
    exit 2
    ;;
esac
