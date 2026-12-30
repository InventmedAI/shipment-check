#!/usr/bin/env bash
# Executed over SSH on a service host. State belongs to one service and environment.
set -Eeuo pipefail
mode=$1
service=$2
image=${3:-}
[[ $service =~ ^[a-z][a-z0-9-]{0,50}$ ]]
cd "/srv/inventmed/$service"
exec 9>.release.lock
flock -w 300 9
read -r port < port
[[ $port =~ ^[0-9]{2,5}$ ]]
for key in DJANGO_SECRET_KEY PLATFORM_BASE_URL PLATFORM_API_KEY KEYCLOAK_URL KEYCLOAK_REALM KEYCLOAK_CLIENT_ID KEYCLOAK_CLIENT_SECRET KEYCLOAK_ROLE; do
  grep -Eq "^$key=.+$" service.env || { echo "Missing runtime setting: $key" >&2; exit 1; }
done
for setting in KEYCLOAK_ENABLED=1 DJANGO_DEBUG=0 INVENTMED_FIXTURES=0; do grep -Fxq "$setting" service.env || exit 1; done
mkdir -p data
probe() {
  local path
  for path in health ready; do
    [[ $(curl -fsS --max-time 4 "http://127.0.0.1:$port/$path" | python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])') == "$(if [[ $path == health ]]; then echo ok; else echo ready; fi)" ]] || return 1
  done
}
activate() {
  local ref=$1
  docker pull "$ref" || return 1
  if docker container inspect "$service" >/dev/null 2>&1; then docker rm -f "$service" >/dev/null || return 1; fi
  local opts=(--env-file service.env -e SERVICE_PREFIX="/$service" -e SQLITE_PATH=/state/db.sqlite3 -v "$PWD/data:/state")
  docker run --rm "${opts[@]}" "$ref" python manage.py migrate --noinput || return 1
  docker run -d --name "$service" --restart unless-stopped -p "127.0.0.1:$port:8000" "${opts[@]}" "$ref" >/dev/null || return 1
  for ((i=0;i<20;i++)); do if probe; then return 0; fi; sleep 2; done
  return 1
}
current='' previous=''
if [[ -f releases ]]; then read -r current previous < releases; fi
case "$mode" in
 deploy) ;;
 rollback) image=$previous ;;
 *) exit 2 ;;
esac
[[ $image =~ ^ghcr\.io/[a-z0-9._/-]+@sha256:[0-9a-f]{64}$ ]]
if [[ $image == "$current" ]] && probe; then exit 0; fi
if activate "$image"; then
  [[ $current == "$image" ]] || { printf '%s %s\n' "$image" "$current" > releases.next && mv releases.next releases; }
else
  if [[ -n $current ]]; then activate "$current" || { echo "Recovery failed" >&2; exit 2; }
  elif docker container inspect "$service" >/dev/null 2>&1; then docker rm -f "$service"; fi
  exit 1
fi
