#!/usr/bin/env bash
#
# Run one deployment job on the production EC2 host, in a throwaway container
# built from the image being deployed.
#
# WHY THIS EXISTS. These eight jobs used to run as `aws ecs run-task` against
# Fargate, which was the last thing keeping ECS alive after production traffic
# moved to EC2. They run here instead: GitHub Actions -> SSM -> this script ->
# `docker run --rm`. Nothing else about the deployment order changes, and any
# job failing here still stops the deployment before the live container is
# replaced.
#
# WHY A WHITELIST AND NOT A COMMAND ARGUMENT. This script is installed with
# root and runs whatever it is asked to. Taking a shell string from a workflow
# would make every one of those a remote root execution path. The caller picks
# a NAME; this file owns what that name runs.
#
# WHY THE IMAGE IS AN ARGUMENT AND NEVER LOOKED UP. `docker inspect` on the
# running container answers "what is live", which is the wrong question: the
# live image can be older than the migrations already applied. Observed in
# production -- live image 4acdd6d80b3d while the database was already at
# b3e9d1a74c52, which only the candidate image recognised as head. Migrations
# must run on the image about to be deployed, so the caller passes it and this
# script never guesses.
#
# Usage:  run_ec2_deploy_job.sh <job-name> <candidate-image-uri>

set -euo pipefail

JOB="${1:-}"
IMAGE="${2:-}"

# Required for the ECR login below. ssm_run_job.sh passes it explicitly
# (`sudo AWS_REGION='...' ...`); under `set -u` an unset value would otherwise
# fail with a bare "unbound variable" halfway down, which is a worse error than
# saying so here.
: "${AWS_REGION:?AWS_REGION is required (ECR login)}"

ENV_FILE="/root/ally-backend-test.env"
DOCKER_NETWORK="ally-test-net"

# Base Secrets Manager ARN. NOT the ECS form that ends ":DATABASE_URL::" --
# that trailing ":<json-key>::" is an ECS secret-selector suffix, not part of
# the ARN, and `get-secret-value` rejects it. The JSON key is selected below.
MIGRATION_SECRET_ARN="${MIGRATION_SECRET_ARN:-arn:aws:secretsmanager:ap-south-1:010724906865:secret:ally/backend/migration-Gy2dvu}"

usage() {
    cat >&2 <<USAGE
usage: $(basename "$0") <job-name> <candidate-image-uri>

jobs (db mode):
  migration-preflight          (migration)  alembic current
  migrate                      (migration)  alembic upgrade head
  embed-industry-seed          (migration)  regenerate root_causes/problems/questions embeddings
  embed-questions              (migration)  embed questions 2130-2229
  embed-diagnostic             (migration)  embed new diagnostic data 2230-3342
  verify-questions             (runtime)    verify questions 2130-2229
  verify-diagnostic            (runtime)    verify new diagnostic data 2230-3342
  runtime-db-check             (runtime)    alembic current
USAGE
    exit 2
}

[ -n "$JOB" ] && [ -n "$IMAGE" ] || usage

# --- the whitelist -----------------------------------------------------------
#
# `db_mode` decides which credential the container gets:
#
#   migration -- the privileged schema-owner DATABASE_URL from Secrets Manager,
#                overriding the one in the env file. Needed to alter schema and
#                to write embeddings.
#   runtime   -- the env file untouched, i.e. the ordinary ally_app role. Read
#                -only checks run as the application does, which is the point:
#                they are verifying what the application will see.

case "$JOB" in
    migration-preflight)
        DB_MODE=migration
        CMD=(alembic current) ;;
    migrate)
        DB_MODE=migration
        CMD=(alembic upgrade head) ;;
    embed-industry-seed)
        DB_MODE=migration
        CMD=(python -m scripts.embedding_migration.02_regenerate_embeddings
             --tables root_causes,problems,questions) ;;
    embed-questions)
        DB_MODE=migration
        CMD=(python scripts/embedding_migration/embed_questions_2130_2229.py) ;;
    embed-diagnostic)
        DB_MODE=migration
        CMD=(python scripts/embedding_migration/embed_new_diagnostic_data_2230_3342.py) ;;
    verify-questions)
        DB_MODE=runtime
        CMD=(python scripts/embedding_migration/verify_questions_2130_2229.py) ;;
    verify-diagnostic)
        DB_MODE=runtime
        CMD=(python scripts/embedding_migration/verify_new_diagnostic_data_2230_3342.py) ;;
    runtime-db-check)
        DB_MODE=runtime
        CMD=(alembic current) ;;
    *)
        echo "unknown job: $JOB" >&2
        usage ;;
esac

[ -f "$ENV_FILE" ] || { echo "missing env file: $ENV_FILE" >&2; exit 1; }

echo "job        : $JOB"
echo "db mode    : $DB_MODE"
echo "image      : $IMAGE"
echo "command    : ${CMD[*]}"
echo

# Authenticate to ECR before pulling.
#
# This script pulls from a PRIVATE registry and, until now, never logged in --
# it relied on a token some earlier run happened to leave on the host. ECR
# tokens last 12 hours, so the whole deploy worked only if another deploy had
# touched the box recently, and failed at this step otherwise:
#
#   pull access denied for .../ally-backend, repository does not exist or may
#   require 'docker login': denied: Your authorization token has expired.
#
# That reads like a missing repository or a permissions problem, which is what
# makes it expensive: it is neither, and it is not intermittent either -- it is
# deterministic on the clock. deploy_ec2_runtime.sh already does exactly this
# before its own pull; this is the same two lines, in the step that runs first.
registry="${IMAGE%%/*}"
aws ecr get-login-password --region "$AWS_REGION" \
    | docker login --username AWS --password-stdin "$registry" >/dev/null

docker pull --quiet "$IMAGE" >/dev/null

if [ "$DB_MODE" = runtime ]; then
    exec docker run --rm \
        --network "$DOCKER_NETWORK" \
        --env-file "$ENV_FILE" \
        "$IMAGE" "${CMD[@]}"
fi

# --- migration mode ----------------------------------------------------------
#
# The privileged URL is read into this shell's environment and handed to docker
# by NAME, not by value: `-e DATABASE_URL` with no "=" tells docker to copy it
# from here. Three things that would otherwise leak it, avoided:
#
#   * no temp file, so there is nothing for a crash to leave behind (the leak
#     deploy_ec2_runtime.sh needed an EXIT trap for),
#   * not on docker's command line, so it never appears in `ps` output,
#   * never echoed, and the trap below clears it on any exit path.
#
# A later `-e` beats --env-file in docker, so this overrides the ally_app URL
# in the env file while every other production variable is still loaded.

clear_secret() { unset DATABASE_URL || true; }
trap clear_secret EXIT INT TERM

SECRET_JSON="$(aws secretsmanager get-secret-value \
    --secret-id "$MIGRATION_SECRET_ARN" \
    --query SecretString \
    --output text)"

DATABASE_URL="$(printf '%s' "$SECRET_JSON" | jq -er '.DATABASE_URL')" || {
    echo "migration secret has no DATABASE_URL key" >&2
    exit 1
}
unset SECRET_JSON
export DATABASE_URL

[ -n "$DATABASE_URL" ] || { echo "migration DATABASE_URL is empty" >&2; exit 1; }
echo "migration credential loaded (value not logged)"
echo

# Not `exec`: that would replace this shell and skip the trap, leaving the
# credential in the environment of whatever inherits it.
docker run --rm \
    --network "$DOCKER_NETWORK" \
    --env-file "$ENV_FILE" \
    -e DATABASE_URL \
    "$IMAGE" "${CMD[@]}"
