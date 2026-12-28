#!/bin/sh
# Run from the extracted release on the destination host.
set -eu
: "${1:?Pass the path to the production env file}" "${2:?Pass the full release commit SHA}"
case "$2" in *[!a-f0-9]*) echo "Invalid commit" >&2; exit 1;; esac
[ "${#2}" -eq 40 ] || exit 1
export RELEASE_TAG="$2"
env_file="$1"
dc() {
    if [ "${CENTRAL_LOGS:-0}" = 1 ]; then
        docker compose --env-file "$env_file" -f docker-compose.production.yml -f infra/release/central-logs.yml "$@"
    else
        docker compose --env-file "$env_file" -f docker-compose.production.yml "$@"
    fi
}
dc config -q
sha256sum -c SHA256SUMS
docker load -i images.tar.gz
for image in tonight-backend tonight-edge tonight-mail; do
    docker image inspect "$image:$RELEASE_TAG" >/dev/null
done
# Abort before touching running services on invalid application settings.
dc run --rm --no-deps api python -c 'from app.factory import create_app; create_app()'
dc run --rm --no-deps -e CONTINUOUS=0 backup
dc up -d --no-build --wait --wait-timeout 240
dc exec -T api python -c 'import requests; requests.get("http://localhost:5000/health/ready",timeout=5).raise_for_status()'
