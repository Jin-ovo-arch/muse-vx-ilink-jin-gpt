"""Exercise the actual Linux receiver + hook, with a simulated iLink endpoint."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

BRIDGE = Path(__file__).resolve().parents[1] / "bridge"

# This module exists only inside the temporary test installation.
FAKE = """
from pathlib import Path
import json, os, time
root = Path(os.environ["ILINK_DATA_DIR"])
def api(method, endpoint, body=None, **kwargs):
    if endpoint.endswith("sendmessage"):
        with (root/"sent").open("a") as f:
            f.write(json.dumps(body["msg"]) + "\\n")
        return {"message_id": "sent-ok"}
    assert endpoint.endswith("getupdates")
    time.sleep(0.05)
    if (root / "down").exists():
        return {"ret": -1}
    cursor = int(body["get_updates_buf"] or 0)
    lines = (root/"feed").read_text().splitlines()
    if cursor >= len(lines):
        return {"msgs": [], "get_updates_buf": str(cursor)}
    return {"msgs": [{"message_id": str(cursor+1), "message_type": 1,
                       "context_token": "secret-ctx", "from_user_id": "owner",
                       "item_list":[{"type":1,"text_item":{"text":lines[cursor]}}]}],
            "get_updates_buf": str(cursor+1)}
"""


class CloudTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = d = Path(tmp.name)
        self.env = dict(os.environ, ILINK_DATA_DIR=str(d), ILINK_HOOK_STATE_DIR=str(d),
                        ILINK_CLIENT=str(d / "ilink-client.py"), ILINK_TYPING="0",
                        HATCH_HOOK_DRY_RUN="0", HATCH_HOOK_RUNTIME=str(d / "runtime"))
        (d / "runtime").write_text('wake(){ echo "$1 $2"; }\nsilent(){ :; }\nlog(){ :; }\n')
        (d / "venv/bin").mkdir(parents=True)
        (d / "venv/bin/python").symlink_to(sys.executable)
        (d / "session.json").write_text('{"bot_token":"fake"}')
        (d / "owner.json").write_text('{"owner_id":"owner"}')
        (d / "feed").touch()
        shutil.copy(BRIDGE / "ilink_service.py", d)
        # Replace all remote calls before either import or CLI dispatch.
        code = (BRIDGE / "ilink.py").read_text()
        marker = 'if __name__ == "__main__":'
        assert code.count(marker) == 1
        (d / "ilink.py").write_text(code.replace(marker, FAKE + "\n" + marker))
        self.addCleanup(self.stop)

    def call(self, arg, *rest, client=False, text=None):
        script = self.d / ("ilink.py" if client else "ilink_service.py")
        return subprocess.check_output([sys.executable, script, arg, *rest], env=self.env,
                                       input=text, text=True, timeout=5).strip()

    def hook(self):
        return subprocess.check_output(["bash", BRIDGE / "examples/muse-hook/ilink-v2.sh"],
                                       env=self.env, text=True, timeout=5).strip()

    def wait(self, predicate, timeout=10):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            state = json.loads(self.call("status"))
            if predicate(state):
                return state
            time.sleep(0.1)
        self.fail(state)

    def stop(self):
        self.call("disable")
        self.wait(lambda s: not s["driver_locked"])

    def test_cloud_without_hook_then_reboot_and_drain(self):
        d = self.d
        (d / "feed").write_text("桥测试\n第一条\n第二条\n第三条\n")
        self.call("enable")
        # No app, wake or worker calls while probe and three messages arrive.
        status = self.wait(lambda s: s["pending"] and s["backlog"] == 2)
        sent = json.loads((d / "sent").read_text())
        self.assertIn("云端直回", sent["item_list"][0]["text_item"]["text"])
        self.assertIsNone(status["hook_age_s"])
        self.assertEqual(json.loads((d / "session.json").read_text())["cursor"], "4")
        self.assertIn("pending_wechat_messages", self.hook())
        self.assertEqual(self.hook(), "")
        self.assertEqual(self.call("run"), "")  # no duplicate receiver
        self.assertEqual(status["pid"], json.loads(self.call("status"))["pid"])
        # Terminate only this test's disposable receiver, then tick like Muse.
        os.kill(status["pid"], 15)
        self.wait(lambda s: not s["driver_locked"])
        (d / "ilink-v2-launch").unlink(missing_ok=True)
        self.hook()
        self.wait(lambda s: s["driver_locked"] and s["pid"] != status["pid"])
        chars = self.call("claim", client=True)
        self.assertNotIn("secret-ctx", chars)
        self.assertIn("第一条", chars)
        self.hook()
        self.assertIn("第二条", self.call("reply", "2", client=True, text="draft"))
        self.hook()
        self.assertIn("第三条", self.call("reply", "2", client=True, text="draft"))
        self.assertIn("SEND_OK", self.call("reply", "2", client=True, text="合并回复"))
        self.assertEqual(len((d / "sent").read_text().splitlines()), 2)
        self.wait(lambda s: not s["pending"] and not s["backlog"] and not s["processing"])
        self.stop()
        self.assertFalse(self.hook())
        self.assertFalse(json.loads(self.call("status"))["driver_locked"])

    def test_reconnect_after_error(self):
        down = self.d / "down"
        down.touch()
        self.call("enable")
        state = self.wait(lambda s: s.get("result") == "poll_failed")
        self.assertNotIn("last_ok", state)
        (self.d / "feed").write_text("恢复\n")
        down.unlink()
        self.wait(lambda s: s.get("result") == "ok" and s["pending"])
        self.assertIn("恢复", self.call("claim", client=True))

    def test_recover_interrupted_commit(self):
        inbox = self.d / "ilink-v2-inbox"
        inbox.mkdir()
        (self.d / "feed").write_text("已接收\n")
        payload = self.call("poll", client=True)
        (inbox / "receiving").write_text(payload)
        # Simulate terminate after cursor persisted but before publication.
        self.call("commit", client=True, text=json.dumps(json.loads(payload)["commit"]))
        self.call("enable")
        self.wait(lambda s: s["pending"] and not s["uncommitted"] and s.get("result") == "ok")
        self.assertIn("已接收", self.call("claim", client=True))
        self.assertIn("SEND_OK", self.call("reply", "1", client=True, text="收到"))
        self.stop()
        status = json.loads(self.call("status"))
        self.assertFalse(status["pending"] or status["backlog"])
