#!/usr/bin/env bash
# Build the app and ops images for arm64 and push them to ECR, then print the
# terraform command that deploys them. Run after the ECR repositories exist
# (infra/terraform/README.md, step 2).
#
#   infra/push-images.sh            # tag = the current commit
#   infra/push-images.sh v3         # any other tag (tags are immutable)
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
backend="$here/../backend"
cd "$here/terraform"

tag="${1:-$(git rev-parse --short HEAD)}"
app="$(terraform output -raw app_repository)"
ops="$(terraform output -raw ops_repository)"
region="$(terraform output -raw region)"

aws ecr get-login-password --region "$region" \
  | docker login --username AWS --password-stdin "${app%%/*}"

# --provenance=false: Lambda refuses the multi-manifest index buildx writes
# when it adds an attestation.
docker buildx build --platform linux/arm64 --provenance=false \
  -t "$app:$tag" --push "$backend"
docker buildx build --platform linux/arm64 --provenance=false \
  -f "$backend/ops.Dockerfile" --build-arg APP_IMAGE="$app:$tag" \
  -t "$ops:$tag" --push "$backend"

echo "pushed $tag; deploy it with:"
echo "  (cd infra/terraform && terraform apply -var image_tag=$tag)"
