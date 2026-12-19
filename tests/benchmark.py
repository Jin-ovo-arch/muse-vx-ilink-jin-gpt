"""Run with python tests/benchmark.py [hook-directory]. No login or network."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

hooks = (Path(sys.argv[1]) if len(sys.argv) > 1 else
         Path(__file__).resolve().parents[1] / "bridge/examples/muse-hook")
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    runtime = root / "runtime"
    runtime.write_text('wake(){ echo "$1"; }\nlog(){ :; }\nsilent(){ echo silent; }\n')
    (root / "owner.json").write_text('{"owner_id":"owner"}')
    fake = root / "client.py"
    fake.write_text("""import time,sys,json
if sys.argv[1]=='poll':
    print(json.dumps({'msgs':[{'from_user_id':'owner'}],'commit':{'ids':['1']}}))
if sys.argv[1]=='typing':
    time.sleep(2)
if sys.argv[1]=='commit':
    json.load(sys.stdin)
""")
    env = dict(os.environ, ILINK_DATA_DIR=temp, ILINK_HOOK_STATE_DIR=temp,
               HATCH_HOOK_RUNTIME=str(runtime), ILINK_CLIENT=str(fake),
               ILINK_TYPING="1", HATCH_HOOK_DRY_RUN="0", ILINK_WARM_IDLE="12")
    env.pop("ILINK_WARM_POLL", None)
    t = time.monotonic()
    out = subprocess.check_output(["bash", hooks / "ilink-watch.sh"], env=env, timeout=10)
    assert b"new_wechat_messages" in out
    print(f"hook start -> wake (2s typing): {time.monotonic()-t:.3f}s")
    pending = root / "ilink-pending.json"
    pending.unlink()
    with subprocess.Popen(["bash", hooks / "ilink-warm-wait.sh"], stdout=subprocess.PIPE, env=env) as proc:
        for _ in range(300):
            if (root / "ilink-warm.json").exists():
                break
            time.sleep(.01)
        time.sleep(.05)
        t = time.monotonic()
        pending.write_text('{"msgs":[{}]}')
        assert b"NEW_MESSAGES" in proc.communicate(timeout=10)[0]
        print(f"pending -> warm worker (arrival 50ms after marker): {time.monotonic()-t:.3f}s")
