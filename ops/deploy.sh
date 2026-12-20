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

# Пароль Grafana живёт вне Git и каталогов релизов, переживает обновления и откаты.
monitoring="$root/.monitoring"
password_file="$monitoring/grafana-admin-password"
install -d -m 700 "$monitoring"
if test -L "$password_file"; then
  echo "Grafana admin password file must not be a symbolic link"; exit 1
fi
if test -e "$password_file" && ! test -f "$password_file"; then
  echo "Grafana admin password path is not a regular file"; exit 1
fi
if ! test -f "$password_file"; then
  temporary="$password_file.tmp.$$"
  rm -f "$temporary"
  password="$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')"
  test "${#password}" = 64 || { echo "Could not generate Grafana admin password"; exit 1; }
  printf 'GF_SECURITY_ADMIN_PASSWORD=%s\n' "$password" > "$temporary"
  unset password
  chmod 600 "$temporary"
  mv -f "$temporary" "$password_file"
fi
chmod 600 "$password_file"
test "$(stat -c %a "$password_file")" = 600
password_line="$(cat "$password_file")"
case "$password_line" in GF_SECURITY_ADMIN_PASSWORD=*) ;; *)
  echo "Grafana admin password file has an invalid format"; exit 1;;
esac
password_value="${password_line#GF_SECURITY_ADMIN_PASSWORD=}"
test "${#password_value}" = 64 || { echo "Grafana admin password has an invalid length"; exit 1; }
case "$password_value" in *[!0-9a-f]*|'')
  echo "Grafana admin password must be hexadecimal"; exit 1;;
esac
unset password_line password_value

cd "$1"
# Public provisioning files must be readable by the unprivileged container UIDs.
chmod -R a+rX ops/monitoring
printf 'APP_REVISION=%s\nSITE=%s\nDOWNLOAD_DIR=%s\nGRAFANA_ADMIN_PASSWORD_FILE=%s\n' \
  "$1" "$2" "$downloads" "$password_file" > release.env
start() {
  docker compose --env-file ../.env --env-file release.env config --quiet
  docker compose --env-file ../.env --env-file release.env up -d --no-build --remove-orphans --wait --wait-timeout 180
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
