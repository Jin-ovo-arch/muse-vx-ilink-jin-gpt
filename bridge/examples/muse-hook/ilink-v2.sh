#!/usr/bin/env bash
# gpt6.3 V2 · Same Muse wake/silent contract. The receiver owns getupdates.
set -euo pipefail
umask 077
source "$HATCH_HOOK_RUNTIME"
root=$(cd "$(dirname "${ILINK_CLIENT:?set ILINK_CLIENT to the installed ilink-client.py}")" && pwd)
if ! decision=$("$root/venv/bin/python" "$root/ilink_service.py" tick); then
  log "V2 hook error: inspect service status"
  exit 1
fi
if [[ -n "$decision" ]]; then
  wake "${decision%% *}" "${decision#* }"
else
  silent "v2: no work"
fi
