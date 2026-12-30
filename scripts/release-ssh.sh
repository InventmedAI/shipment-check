#!/usr/bin/env bash
set -euo pipefail
: "${DEPLOY_HOST:?}" "${DEPLOY_USER:?}" "${SSH_KEY:?}" "${KNOWN_HOSTS:?}"
[[ $DEPLOY_HOST =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ && $DEPLOY_USER =~ ^[a-z_][a-z0-9_-]*$ ]]
service=$(python -c 'import yaml; print(yaml.safe_load(open("service.yaml"))["name"])')
[[ $service =~ ^[a-z][a-z0-9-]{0,50}$ ]]
[[ $1 == rollback || ( $1 == deploy && ${2:-} =~ ^ghcr\.io/[a-z0-9._/-]+@sha256:[0-9a-f]{64}$ ) ]]
dir=$(mktemp -d)
trap 'rm -f "$dir/key" "$dir/hosts"; rmdir "$dir"' EXIT
chmod 700 "$dir"
(umask 077; printf '%s\n' "$SSH_KEY" > "$dir/key"; printf '%s\n' "$KNOWN_HOSTS" > "$dir/hosts")
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$dir/hosts" -i "$dir/key" "$DEPLOY_USER@$DEPLOY_HOST" bash -s -- "$1" "$service" "${2:-}" < deploy/release.sh
