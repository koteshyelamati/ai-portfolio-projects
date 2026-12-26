#!/usr/bin/env bash
# Pull an official image from the ECR Public mirror, falling back to Docker Hub and tagging it
# with the mirror name, so Testcontainers / Compose find it locally either way.
# ECR Public answers "Data limit exceeded" to anonymous pulls from busy shared runner IPs.
#
#   scripts/pull-image.sh postgres:16-alpine
set -euo pipefail

image="$1"
mirror="public.ecr.aws/docker/library/$image"

for attempt in 1 2 3; do
  if docker pull -q "$mirror"; then
    exit 0
  fi
  echo "ECR Public pull failed (attempt $attempt), trying Docker Hub" >&2
  if docker pull -q "$image"; then
    docker tag "$image" "$mirror"
    exit 0
  fi
  sleep $((attempt * 10))
done
echo "Could not pull $image from ECR Public or Docker Hub" >&2
exit 1
