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
publish_apk="${3:-false}"
case "$publish_apk" in true|false) ;; *) echo "Expected Android release state true or false"; exit 1;; esac
docker image inspect "f1-insight:$1" >/dev/null
downloads="$root/downloads"
candidate="$downloads/$1.apk"
install -d -m 755 "$downloads"
if test "$publish_apk" = true; then
  test -f "$candidate" || { echo "Signed APK candidate is missing"; exit 1; }
fi
cd "$1"
printf 'APP_REVISION=%s\nSITE=%s\nDOWNLOAD_DIR=%s\n' "$1" "$2" "$downloads" > release.env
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
if test "$publish_apk" = true; then
  temporary="$downloads/.f1-insight.apk.$$"
  rm -f "$temporary"
  install -m 0644 "$candidate" "$temporary"
  mv -f "$temporary" "$downloads/f1-insight.apk"
  rm -f "$candidate"
fi
