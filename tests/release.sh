#!/usr/bin/env bash
# Exercise the release state machine with fake Docker and health responses.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/host/demo" "$tmp/bin"
export MOCK_HOST="$tmp/host/demo"
sed 's|/srv/inventmed/\$service|$MOCK_HOST|' deploy/release.sh > "$tmp/release.sh"
for key in DJANGO_SECRET_KEY PLATFORM_BASE_URL PLATFORM_API_KEY KEYCLOAK_URL KEYCLOAK_REALM KEYCLOAK_CLIENT_ID KEYCLOAK_CLIENT_SECRET KEYCLOAK_ROLE; do echo "$key=test"; done > "$MOCK_HOST/service.env"
printf '%s\n' KEYCLOAK_ENABLED=1 DJANGO_DEBUG=0 INVENTMED_FIXTURES=0 >> "$MOCK_HOST/service.env"
echo 18001 > "$MOCK_HOST/port"
cat > "$tmp/bin/docker" <<'STUB'
#!/usr/bin/env bash
case "$1" in
  pull) exit 0 ;;
  container) test -f "$MOCK_HOST/running" ;;
  rm) rm -f "$MOCK_HOST/running" ;;
  run)
    if [[ $2 == -d ]]; then
      ref=${!#}
      [[ $ref != "${FAIL_IMAGE:-}" ]] || exit 1
      echo "$ref" > "$MOCK_HOST/running"
    fi ;;
  *) exit 2 ;;
esac
STUB
cat > "$tmp/bin/curl" <<'STUB'
#!/usr/bin/env bash
test -s "$MOCK_HOST/running" || exit 1
case "${!#}" in */health) echo '{"status":"ok"}';; */ready) echo '{"status":"ready"}';; *) exit 2;; esac
STUB
if [[ $(uname -s) == MINGW* ]]; then
  printf '%s\n' '#!/bin/sh' 'exit 0' > "$tmp/bin/flock"
  printf '%s\n' '#!/bin/sh' 'exec python "$@"' > "$tmp/bin/python3"
fi
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH"
a=ghcr.io/example/demo@sha256:$(printf 'a%.0s' {1..64})
b=ghcr.io/example/demo@sha256:$(printf 'b%.0s' {1..64})
if bash "$tmp/release.sh" rollback demo; then exit 1; fi
bash "$tmp/release.sh" deploy demo "$a"
if FAIL_IMAGE="$b" bash "$tmp/release.sh" deploy demo "$b"; then exit 1; fi
[[ $(cat "$MOCK_HOST/running") == "$a" ]]
bash "$tmp/release.sh" deploy demo "$b"
bash "$tmp/release.sh" deploy demo "$b"
[[ $(cat "$MOCK_HOST/releases") == "$b $a" ]]
bash "$tmp/release.sh" rollback demo
[[ $(cat "$MOCK_HOST/releases") == "$a $b" && $(cat "$MOCK_HOST/running") == "$a" ]]
echo "Release transitions passed"

