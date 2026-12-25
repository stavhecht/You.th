# The maintenance image for the serverless deployment (infra/terraform): the app
# image plus scripts/, run as a one-off ECS task for `scripts.migrate`,
# `scripts.seed_admin --random-password`, `scripts.reembed_sources` and the
# scheduled `scripts.prune_contacts`. The app image keeps scripts/ out
# (.dockerignore), so nothing serving traffic can migrate a database; this image
# serves none. Its own ignore file is ops.Dockerfile.dockerignore.
#
#   docker buildx build --platform linux/arm64 -f ops.Dockerfile \
#       --build-arg APP_IMAGE=<app image> -t <ops image> .
ARG APP_IMAGE
FROM ${APP_IMAGE}
COPY scripts/ scripts/
