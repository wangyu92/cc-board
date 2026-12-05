#!/bin/sh
# Build and (re)start the cc-board container. Run it again after changing code or .env.
# The container uses restart: unless-stopped, so Docker brings it back after a reboot.
set -e
cd "$(dirname "$0")"

if [ "$(id -u)" = 0 ]; then
  echo "Do not run as root. Run as the user who owns ~/.claude (that user must be in the docker group)." >&2
  exit 1
fi

if [ ! -f .env ]; then
  tz=$(readlink /etc/localtime 2>/dev/null | sed -n 's|.*zoneinfo/||p')
  [ -n "$tz" ] || tz=$(cat /etc/timezone 2>/dev/null || true)
  [ -n "$tz" ] || tz=UTC
  cat > .env <<ENV
CCB_HOME=$HOME
CCB_UID=$(id -u)
CCB_GID=$(id -g)
CCB_TZ=$tz
CCB_HOST=127.0.0.1
CCB_PORT=8791
CCB_AUTH=always
CCB_LANG=en
CCB_SUMMARY_MODEL=
CCB_DONE_MIN=120
CCB_OLD_HOURS=24
CCB_REMIND_MIN=5
CCB_POLL_SEC=3
CCB_AGENT_STALE_MIN=30
ENV
  echo "Created .env. To change settings, edit .env and run ./start.sh again."
fi
. ./.env

# Create the mounted folders first; otherwise Docker creates them owned by root and the server cannot use them
mkdir -p "$CCB_HOME/.cache/cc-board"
for d in "$CCB_HOME/.config/cc-board" "$CCB_HOME/.config/anthropic"; do
  [ -d "$d" ] || { mkdir -p "$d"; chmod 700 "$d"; }
done
key="$CCB_HOME/.config/cc-board/key"
if [ ! -s "$key" ]; then
  (umask 077; head -c 18 /dev/urandom | base64 | tr '+/' '-_' > "$key")
  echo "Created access key: $key"
fi
[ -s "$CCB_HOME/.config/anthropic/api_key" ] || echo "Summaries off: no $CCB_HOME/.config/anthropic/api_key (optional)."

# Reply box: the tmux socket folder must exist, or Docker would create it as root and break tmux
if [ "${CCB_SEND:-off}" != "off" ] && [ ! -d "${CCB_TMUX_DIR:-/nonexistent}" ]; then
  echo "CCB_SEND is on but CCB_TMUX_DIR (${CCB_TMUX_DIR:-unset}) does not exist. Start tmux first or fix .env." >&2
  exit 1
fi
docker compose up -d --build --force-recreate
# The first start can take tens of seconds on slow disks; wait until the port answers (skipped without curl)
if command -v curl >/dev/null 2>&1; then
  i=0
  until curl -s -o /dev/null "http://127.0.0.1:$CCB_PORT/" 2>/dev/null; do
    i=$((i + 1)); [ $i -le 120 ] || { echo "Not up after 2 minutes. Check: docker logs cc-board" >&2; exit 1; }
    sleep 1
  done
fi
echo "Open http://$CCB_HOST:$CCB_PORT/  (CCB_AUTH=$CCB_AUTH, access key in $key)"
