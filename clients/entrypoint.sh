#!/bin/sh
set -eu

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

CLIENT_MODE="$(python3 -c 'import json, os; p=os.environ.get("HARDWARESTATUS_CONFIG_FILE") or os.environ.get("HERMESSTATUS_CONFIG_FILE"); print(json.load(open(p, encoding="utf-8")).get("mode", "physical") if p else "physical")' 2>/dev/null || printf unknown)"
case "$CLIENT_MODE:${HERMES_EXPORT_ENABLED:-true}" in
  physical:1|physical:true|physical:TRUE|physical:yes|physical:YES|physical:on|physical:ON)
    (
      while :; do
        python3 /app/export-hermes-status.py || true
        sleep "${HERMES_EXPORT_INTERVAL:-600}"
      done
    ) &
    ;;
esac

case "${CLIENT:-linux}" in
  linux|client-linux|client-linux.py)
    exec python3 /app/client-linux.py
    ;;
  psutil|client-psutil|client-psutil.py)
    exec python3 /app/client-psutil.py
    ;;
  *)
    echo "Unknown CLIENT='$CLIENT'. Use 'linux' or 'psutil'." >&2
    exit 2
    ;;
esac
