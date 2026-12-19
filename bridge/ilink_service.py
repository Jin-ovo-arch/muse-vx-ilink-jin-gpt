#!/usr/bin/env python3
"""gpt6.3 V2. Linux cloud receiver. Only the Muse hook may call wake()."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import ilink

STATE = Path(ilink._hook_state_dir())
ENABLED = STATE / "ilink-v2.enabled"
DRIVER = STATE / "ilink-driver.lock"  # same lock as V1
STATUS = STATE / "ilink-v2-status.json"
TICK = STATE / "ilink-v2-hook"
WAKE = STATE / "ilink-v2-wake"
ALERT = STATE / "ilink-v2-alert.json"
PENDING = STATE / "ilink-pending.json"
PROCESSING = STATE / "ilink-processing.json"
INBOX = STATE / "ilink-v2-inbox"
TRANSACTION = INBOX / "receiving"
LEGACY = STATE / "ilink-commit-pending.json"
CLIENT = [sys.executable, str(Path(__file__).with_name("ilink.py"))]
MAX_BATCHES = 1000


def read(path, default=None):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return default


def write(path, value):
    ilink._save_json_atomic(str(path), value)


def stamp(path):
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return 0


def age(path):
    t = stamp(path)
    return max(0, int(time.time() - t)) if t else None


@contextlib.contextmanager
def lock(path):
    with path.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def event(kind, **fields):
    # Only infrastructure events, never user IDs, errors containing URLs or text.
    try:
        path = STATE / "ilink-v2-events.jsonl"
        if path.exists() and path.stat().st_size > 256000:
            path.replace(path.with_suffix(".previous"))
        with path.open("a") as out:
            out.write(json.dumps(dict(ts=int(time.time()), event=kind, **fields)) + "\n")
    except OSError:
        pass


def ready():
    return sorted(INBOX.glob("*.json"))


def publish():
    # One producer at a time, and the worker only removes/renames pending.
    with lock(STATE / "ilink-v2-publish.lock") as acquired:
        if not acquired:
            return
        if PENDING.exists():
            # A leftover V1 empty queue should never hold up subsequent batches.
            try:
                obj = read(PENDING, {})
                if isinstance(obj, dict) and isinstance(obj.get("msgs"), list):
                    if obj["msgs"]:
                        return
                    PENDING.unlink(missing_ok=True)
                elif PENDING.exists():
                    raise ValueError
            except ValueError:
                # Keep corrupt content for local inspection, never discard it.
                if PENDING.exists():
                    PENDING.rename(STATE / f"ilink-pending.corrupt-{time.time_ns()}")
                    event("pending_corrupt")
        files = ready()
        if files:
            files[0].replace(PENDING)


def commit(payload):
    if not ilink.load_session().get("bot_token"):
        raise ConnectionError("no_session")
    if not isinstance(payload, dict) or "cursor" not in payload or "ids" not in payload:
        raise ValueError("bad commit")
    # The normal CLI prints COMMIT_OK. Keep stdout reserved for hook RPC.
    with contextlib.redirect_stdout(sys.stderr):
        if ilink.commit_payload(payload):
            raise ValueError("commit failed")


def recover():
    # A crash before/after commit leaves the same transaction. Replaying
    # commit is idempotent. Rename publishes it once, on the same filesystem.
    if LEGACY.exists():
        commit(read(LEGACY))
        LEGACY.unlink()
    if TRANSACTION.exists():
        batch = read(TRANSACTION)
        if not isinstance(batch["msgs"], list):
            raise ValueError("bad msgs")
        commit(batch["commit"])
        if batch["msgs"]:
            TRANSACTION.replace(INBOX / f"{time.time_ns():021d}.json")
        else:
            TRANSACTION.unlink()
        event("committed", count=len(batch["msgs"]))
    publish()


def probe(msgs):
    if len(msgs) != 1:
        return False
    msg = msgs[0]
    if (msg.get("kind") != "text" or msg.get("text", "").strip() not in ("桥测试", "/桥测试")
            or not msg.get("message_id") or not msg.get("context_token")
            or msg.get("from_user_id") not in ilink.load_owner_ids()):
        return False
    seconds = age(TICK)
    tick = f"{seconds} 秒前" if seconds is not None else "暂无记录"
    reply = f"微信桥在线（云端直回）· {time.strftime('%H:%M:%S UTC', time.gmtime())}。最近一次 Muse Hook：{tick}。这条未调用 Muse。"
    with contextlib.redirect_stdout(sys.stderr):
        rc = ilink.cmd_send(msg["from_user_id"], msg["context_token"], reply,
                            key="bridge-probe-" + str(msg["message_id"]))
    event("probe_sent" if rc == 0 else "probe_failed")
    # On failure keep it in the regular worker queue.
    return rc == 0


def receive():
    recover()
    if len(ready()) >= MAX_BATCHES:
        return "queue_full"
    result = subprocess.run(CLIENT + ["poll"], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120)
    if result.returncode:
        return {b"NO_TOKEN": "token_expired", b"TOKEN_EXPIRED": "token_expired",
                b"TOKEN_STALE": "token_stale"}.get(result.stdout.strip(), "poll_failed")
    batch = json.loads(result.stdout)
    msgs = batch["msgs"]
    if not isinstance(msgs, list) or not isinstance(batch["commit"], dict):
        raise ValueError("poll schema")
    if msgs:
        event("received", count=len(msgs))
        if probe(msgs):
            batch["msgs"] = []
        write(TRANSACTION, batch)
        recover()
        if batch["msgs"] and os.getenv("ILINK_TYPING", "1") == "1":
            # Reaped by subprocess on subsequent launches. Never inherits locks.
            subprocess.Popen(["timeout", "3"] + CLIENT + ["typing", msgs[0]["from_user_id"], "start"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    else:
        commit(batch["commit"])
    return "ok"


def run():
    with lock(DRIVER) as acquired:
        if not acquired or not ENABLED.exists():
            return
        INBOX.mkdir(mode=0o700, exist_ok=True)
        info = read(STATUS, {})
        info.update(pid=os.getpid(), started=int(time.time()))
        event("started", pid=os.getpid())
        while ENABLED.exists():
            # Last line of defence against a wedged child or a blocked request.
            # Next independent hook/cron invocation can then reacquire DRIVER.
            signal.alarm(165)
            start = time.monotonic()
            info["loop"] = int(time.time())
            write(STATUS, info)
            (STATE / "ilink-heartbeat").touch()
            try:
                outcome = receive()
            except subprocess.TimeoutExpired:
                outcome = "poll_timeout"
            except Exception as exc:
                outcome = "failed_" + type(exc).__name__
            now = int(time.time())
            if info.get("result") != outcome:
                event("result", result=outcome)
            info.update(result=outcome, finished=now)
            if outcome == "ok":
                gap = now - info.get("last_ok", now)
                if gap > 90:
                    event("poll_gap", seconds=gap)
                info.update(last_ok=now, failures=0, failing_since=0)
                delay = max(0, 0.4 - (time.monotonic() - start))
            else:
                count = info.get("failures", 0) + 1
                info.update(failures=count, failing_since=info.get("failing_since") or now)
                delay = 60 if outcome == "token_expired" else min(30, 2 ** min(count - 1, 5))
            write(STATUS, info)
            signal.alarm(0)
            until = time.monotonic() + delay
            while ENABLED.exists() and time.monotonic() < until:
                time.sleep(max(0, min(0.5, until - time.monotonic())))
        event("stopped")


def ensure():
    if not ENABLED.exists():
        return
    with lock(DRIVER) as free:
        if not free:
            return
    with lock(STATE / "ilink-v2-launch.lock") as acquired:
        last = STATE / "ilink-v2-launch"
        if not acquired or time.time() - stamp(last) < 3:
            return
        last.touch()
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "run"],
                         start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        event("launch_requested")


def status():
    with lock(DRIVER) as free:
        result = dict(read(STATUS, {}), enabled=ENABLED.exists(), driver_locked=not free,
                      hook_age_s=age(TICK), wake_age_s=age(WAKE), backlog=len(ready()),
                      pending=PENDING.exists(), processing=PROCESSING.exists(),
                      uncommitted=TRANSACTION.exists() or LEGACY.exists())
    for step in ("claim", "sent", "send-failed"):
        result[step + "_age_s"] = age(STATE / ("ilink-v2-" + step))
    if result.get("last_ok"):
        result["poll_ok_age_s"] = int(time.time()) - result["last_ok"]
    return result


def tick():
    if not ENABLED.exists() or os.getenv("HATCH_HOOK_DRY_RUN") == "1":
        return
    gap = age(TICK)
    if gap is not None and gap > 30:
        event("hook_gap", seconds=gap)
    TICK.touch()
    ensure()
    publish()
    now = time.time()
    info = read(STATUS, {})
    alert = read(ALERT, {})
    issue = None
    if info.get("result") == "token_expired":
        issue = "token_expired"
    elif ((info.get("failing_since") and now - info["failing_since"] > 120)
          or now - (stamp(STATUS) or stamp(ENABLED)) > 180):
        issue = "poll_failing"
    if issue and (alert.get("kind") != issue or now - alert["at"] > 3600):
        write(ALERT, {"kind": issue, "at": now})
        return issue, {"reason": info.get("result", "not_running")}
    if alert and not issue and info.get("result") == "ok" and now - info["last_ok"] < 90:
        ALERT.unlink()
        return "recovered", {"kind": alert["kind"]}
    proc = stamp(PROCESSING)
    if proc and now - proc < 600:
        return
    if not proc and not PENDING.exists():
        return
    try:
        warm = read(STATE / "ilink-warm.json", {})
        if not isinstance(warm, dict) or not all(isinstance(warm.get(k), (int, float))
                                                for k in ("heartbeat", "until")):
            warm = {}
    except ValueError:
        warm = {}
    if not proc and 0 <= now - warm.get("heartbeat", 0) <= 8 and now < warm.get("until", 0):
        return
    if now - stamp(WAKE) < 8 and stamp(PENDING) <= stamp(WAKE):
        return
    path = PROCESSING if proc else PENDING
    batch = read(path, {})
    if batch.get("msgs"):
        WAKE.touch()
        event("wake_requested", count=len(batch["msgs"]))
        return "pending_wechat_messages", {"pending_file": str(path), "count": len(batch["msgs"])}


def main(command):
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True)
    if command == "run":
        run()
    elif command == "enable":
        if not ilink.load_session().get("bot_token") or not ilink.load_owner_ids():
            sys.exit("Login and bind first. No service started.")
        ENABLED.touch()
        ensure()
        print("V2_ENABLED")
    elif command == "disable":
        ENABLED.unlink(missing_ok=True)
        print("V2_DISABLED: wait for driver_locked=false before switching")
    elif command == "ensure":
        ensure()
    elif command == "status":
        print(json.dumps(status()))
    elif command == "tick":
        with lock(STATE / "ilink-v2-tick.lock") as acquired:
            decision = tick() if acquired else None
            if decision:
                print(decision[0], json.dumps(decision[1], separators=(",", ":")))
    else:
        sys.exit("usage: ilink_service.py enable|disable|status|ensure|run|tick")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "")
