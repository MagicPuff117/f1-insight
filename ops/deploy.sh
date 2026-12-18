#!/bin/sh
# Выполняется от пользователя деплоя на VPS. Вход: SHA проекта и DNS-имя.
set -eu
umask 077
root="$HOME/f1-insight"
cd "$root"
test -f .env && test "$(stat -c %a .env)" = 600 || { echo "Expected ~/f1-insight/.env with mode 600"; exit 1; }
case "$1" in *[!0-9a-f]*|'') exit 1;; esac
test "${#1}" = 40
case "$2" in *[!a-z0-9.-]*|'') exit 1;; esac
docker image inspect "f1-insight:$1" >/dev/null
cd "$1"
printf 'APP_REVISION=%s\nSITE=%s\n' "$1" "$2" > release.env
start() {
  docker compose --env-file ../.env --env-file release.env up -d --no-build --wait --wait-timeout 120
}
if ! start; then
  if test -L "$root/current"; then
    echo "Container startup failed; restoring previous release"
    cd "$root/current"
    start
  fi
  exit 1
fi
cd "$root"
ln -sfn "$1" current
