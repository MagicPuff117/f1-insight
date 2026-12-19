#!/bin/sh
# Read-only VPS evidence for the recording. Never dump container environments.
set -eu
cd "$HOME/f1-insight/current"
printf 'UTC: '
date -u '+%F %T'
printf 'Boot ID: '
cat /proc/sys/kernel/random/boot_id
printf 'Docker at boot: '
systemctl is-enabled docker
revision=$(basename "$(pwd -P)")
printf 'Release: %s\n' "$revision"
docker ps --filter label=com.docker.compose.project=f1-insight \
  --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}'
app=$(docker ps -q --filter label=com.docker.compose.project=f1-insight \
  --filter label=com.docker.compose.service=app)
test -n "$app"
docker inspect --format 'Restart: {{.HostConfig.RestartPolicy.Name}}{{range .Mounts}}{{if eq .Destination "/srv/.state"}} | State: {{.Name}}{{end}}{{end}}' "$app"
docker exec "$app" python -c '
import json, sys, urllib.request
with urllib.request.urlopen("http://127.0.0.1:8000/api/health",timeout=5) as r:
    revision = json.load(r)["revision"]
    print("API:", revision)
    if revision != sys.argv[1]:
        sys.exit("API revision differs from deployed directory")
' "$revision"
sha256sum ../downloads/f1-insight.apk
