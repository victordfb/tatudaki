#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."

set -- registerSchemas
[ -n "${REGISTRY_URL:-}" ] && set -- "$@" "-PregistryUrl=$REGISTRY_URL"
[ "${DRY_RUN:-}" = "true" ] && set -- "$@" "-PdryRun=true"
[ "${REQUIRE_REGISTRY:-}" = "true" ] && set -- "$@" "-PrequireRegistry=true"
exec ./gradlew "$@"
