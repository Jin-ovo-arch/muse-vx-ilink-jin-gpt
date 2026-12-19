#!/usr/bin/env bash
# Warm wait: after sending a reply, the worker stays alive for a short
# idle window instead of exiting, so a follow-up message from the user
# is handled by the already-warm worker (context loaded) instead of
# paying a full cold start per message.
#
# Protocol: this script owns the marker file $STATE_DIR/ilink-warm.json
# ({since, activity, heartbeat, until}). While the marker's heartbeat
# is fresh, the hook script does NOT wake a second worker for newly
# landed batches — this waiter sees the pending file within one polling interval
# and the worker claims it. If the worker dies, the heartbeat goes
# stale and the hook resumes normal waking on its own (self-healing).
#
# Run it once after each reply. It blocks, refreshing the heartbeat,
# and prints exactly one line:
#   NEW_MESSAGES  a batch is waiting in the pending queue — claim it
#                 and handle it WITHOUT re-reading context files
#   IDLE_TIMEOUT  nobody spoke for ILINK_WARM_IDLE seconds — exit
#   TOTAL_CAP     this warm session hit ILINK_WARM_TOTAL seconds
#                 since it started — exit (next message wakes fresh)
#
# Env: ILINK_HOOK_STATE_DIR (legacy alias ILINK_HOOK_STATE),
#      ILINK_WARM_IDLE (default 180), ILINK_WARM_TOTAL (default 1800),
#      ILINK_WARM_POLL (default 0.2).
set -eu
umask 077
# 金-gpt: one process, no jq/date forks or heartbeat write on every check.
exec python3 - <<'PYTHON'
import json
import math
import os
from pathlib import Path
import time

state = Path(os.getenv("ILINK_HOOK_STATE_DIR") or os.getenv("ILINK_HOOK_STATE")
             or Path.home() / "hooks/state")
state.mkdir(parents=True, exist_ok=True)
warm = state / "ilink-warm.json"
pending = state / "ilink-pending.json"
tmp = warm.with_suffix(f".tmp.{os.getpid()}")


def read(path):
    try:
        obj = json.loads(path.read_bytes())
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def seconds(name, default):
    try:
        value = float(os.getenv("ILINK_WARM_" + name, default))
        return value if math.isfinite(value) and value >= 0 else default
    except ValueError:
        return default


interval = max(0.05, seconds("POLL", 0.2))
start = time.time()
since = read(warm).get("since", start)
if not isinstance(since, (int, float)) or not 0 < since <= start:
    since = start
cap = since + seconds("TOTAL", 1800)
deadline = min(start + seconds("IDLE", 180), cap)
heartbeat = 0
while True:
    now = time.time()
    if now >= heartbeat:
        tmp.write_text(json.dumps(dict(since=since, activity=start,
                                       heartbeat=int(now), until=int(cap))))
        tmp.replace(warm)
        heartbeat = now + 2
    msgs = read(pending).get("msgs")
    if isinstance(msgs, list) and msgs:
        print("NEW_MESSAGES")
        break
    if now >= deadline:
        warm.unlink(missing_ok=True)
        print("TOTAL_CAP" if now >= cap else "IDLE_TIMEOUT")
        break
    time.sleep(min(interval, heartbeat - now, deadline - now))
PYTHON
