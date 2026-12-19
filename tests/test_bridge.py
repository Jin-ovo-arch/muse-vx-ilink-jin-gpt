"""Offline tests. Explicitly isolate all state and block real requests."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

BRIDGE = Path(__file__).resolve().parents[1] / "bridge"
HOOKS = BRIDGE / "examples" / "muse-hook"


class BridgeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(ILINK_DATA_DIR=tmp.name, ILINK_HOOK_STATE_DIR=tmp.name,
                        ILINK_VOICE_MODEL=tmp.name, ILINK_VOICE_MODE="auto")
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        spec = importlib.util.spec_from_file_location("ilink", BRIDGE / "ilink.py")
        self.m = m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.save_session({"bot_token": "test"})
        m.save_owner("owner")
        self.item = {"type": 3, "voice_item": {"text": "语音", "playtime": 3000}}
        self.msg = {"message_type": 1, "message_id": "11", "context_token": "ctx",
                    "from_user_id": "owner", "item_list": [self.item]}
        self.batch = {"get_updates_buf": "next", "msgs": [self.msg]}
        net = patch.object(m.urllib.request, "urlopen", side_effect=AssertionError("network"))
        net.start()
        self.addCleanup(net.stop)

    def poll(self):
        out = io.StringIO()
        with patch.object(self.m, "api", return_value=self.batch), contextlib.redirect_stdout(out):
            self.assertEqual(self.m.cmd_poll(), 0)
        return json.loads(out.getvalue())

    def test_bind(self):
        m = self.m
        Path(m._owner_path()).unlink()
        with patch.object(m, "api", return_value=self.batch), patch.object(
                m, "_send_raw", return_value={"message_id": "ok"}) as send:
            self.assertEqual(m.cmd_bind(2), 0)
            self.assertEqual(send.call_count, len(m.WELCOME_MESSAGES))
        self.assertEqual(m.load_contacts()["owner"]["context_token"], "ctx")
        self.assertEqual(m.load_session()["cursor"], "next")

    def test_transcript_fast_path_commit_and_dedupe(self):
        with patch.object(self.m, "download_media_item") as download:
            batch = self.poll()
            download.assert_not_called()
        self.assertEqual(batch["msgs"][0]["voice_source"], "wechat")
        self.assertNotIn("cursor", self.m.load_session())
        with patch("sys.stdin", io.StringIO(json.dumps(batch["commit"]))):
            self.assertEqual(self.m.cmd_commit(), 0)
        self.assertEqual(self.poll()["msgs"], [])

    def test_stranger_rejected_before_download(self):
        self.msg["from_user_id"] = "unknown"
        self.item["voice_item"].clear()
        with patch.object(self.m, "download_media_item") as download:
            self.assertEqual(self.poll()["msgs"], [])
            download.assert_not_called()

    def test_voice_missing_model(self):
        self.item["voice_item"].clear()
        with patch.object(self.m, "download_media_item", return_value="a.silk"):
            entry = self.poll()["msgs"][0]
        self.assertEqual(entry["voice_error"], "model_missing")
        self.assertEqual(entry["text"], "")

    def test_voice_local_and_fallback(self):
        os.environ["ILINK_VOICE_MODE"] = "local"
        for name in ("tokens.txt", "model.int8.onnx"):
            (self.root / name).touch()
        result = subprocess.CompletedProcess([], 0, '{"text":"你好","lang":"yue"}')
        with patch.object(self.m, "download_media_item", return_value="a.silk"), patch.object(
                subprocess, "run", side_effect=[result, subprocess.TimeoutExpired("asr", 15)]):
            first = self.poll()["msgs"][0]
            self.assertEqual((first["text"], first["voice_lang"]), ("你好", "yue"))
            second = self.poll()["msgs"][0]
            self.assertEqual((second["text"], second["voice_error"]), ("语音", "TimeoutExpired"))

    def test_ticket_merge_and_corrupt_cache(self):
        m = self.m
        m.save_contacts({"owner": {"typing_ticket": "ticket"}})
        self.poll()
        self.assertEqual(m.load_contacts()["owner"]["typing_ticket"], "ticket")
        Path(m.CONTACTS_FILE).write_text("[")
        self.poll()
        self.assertEqual(Path(m.CONTACTS_FILE).read_text(), "[")

    def test_reply_retry_and_idempotency(self):
        m = self.m
        path = self.root / "ilink-processing.json"
        path.write_text(json.dumps(self.poll()))
        with patch.object(m, "api", side_effect=[TimeoutError(), {"message_id": "reply"}]) as send, \
                patch.object(time, "sleep") as sleep, patch("sys.stdin", io.StringIO("hello")):
            self.assertEqual(m.cmd_reply("11"), 0)
            sleep.assert_called_once_with(0.35)
            self.assertEqual(send.call_args_list[0].args[2]["msg"]["client_id"],
                             send.call_args_list[1].args[2]["msg"]["client_id"])
            self.assertEqual(m.cmd_send("owner", "ctx", "hello", key="11"), 0)
            self.assertEqual(send.call_count, 2)

    def test_claim_merge_and_reply(self):
        m = self.m
        pending = self.root / "ilink-pending.json"
        proc = self.root / "ilink-processing.json"
        pending.write_text(json.dumps(self.poll()))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(m.cmd_claim(), 0)
            self.assertNotIn("context_token", output.getvalue())
            self.msg.update(message_id="12", context_token="new-ctx")
            pending.write_text(json.dumps(self.poll()))
            self.assertEqual(m.cmd_claim(), 0)
            self.assertIn("NO_BATCH", output.getvalue())
            with patch.object(m, "api", return_value={"message_id": "ok"}) as send:
                with patch("sys.stdin", io.StringIO("draft")):
                    self.assertEqual(m.cmd_reply("bad"), 1)
                    self.assertEqual(m.cmd_reply("11"), 0)
                send.assert_not_called()
                self.assertIn("MORE_MESSAGES", output.getvalue())
                self.assertNotIn("new-ctx", output.getvalue())
                self.assertEqual(len(json.loads(proc.read_text())["msgs"]), 2)
                with patch("sys.stdin", io.StringIO("combined")):
                    self.assertEqual(m.cmd_reply("11"), 0)
                self.assertEqual(send.call_args.args[2]["msg"]["context_token"], "new-ctx")
                self.assertFalse(proc.exists())
                self.assertFalse(pending.exists())

    def test_reply_mixed_users_refused(self):
        path = self.root / "ilink-processing.json"
        path.write_text(json.dumps({"msgs": [self.msg, dict(self.msg, from_user_id="other")]}))
        with patch.object(self.m, "api") as send:
            with patch("sys.stdin", io.StringIO("test")):
                self.assertEqual(self.m.cmd_reply("11"), 1)
            send.assert_not_called()

    def test_hook_does_not_wait_for_typing_or_hold_locks(self):
        runtime = self.root / "runtime.sh"
        runtime.write_text('wake(){ echo "$1"; }\nsilent(){ echo silent; }\nlog(){ :; }\n')
        cli = self.root / "fake.py"
        cli.write_text("""import sys, time, json, pathlib
root=pathlib.Path(__file__).parent
if sys.argv[1]=='poll':
    print(json.dumps({'msgs':[{'from_user_id':'owner'}],'commit':{'ids':['11']}}))
elif sys.argv[1]=='typing':
    (root/'typing').touch()
    time.sleep(2)
elif sys.argv[1]=='commit':
    assert (root/'ilink-pending.json').exists()
    (root/'commit').write_text(sys.stdin.read())
""")
        env = dict(os.environ, HATCH_HOOK_RUNTIME=str(runtime), ILINK_CLIENT=str(cli),
                   ILINK_TYPING="1", HATCH_HOOK_DRY_RUN="0")
        data = subprocess.check_output(["bash", HOOKS / "ilink-watch.sh"],
                                       env=env, timeout=1.7, text=True)
        self.assertIn("new_wechat_messages", data)
        self.assertEqual(json.loads((self.root / "commit").read_text())["ids"], ["11"])
        for name in ("ilink-driver.lock", "ilink-watch.lock"):
            subprocess.run(["flock", "-n", self.root / name, "true"], check=True)

    def test_warm(self):
        env = dict(os.environ, ILINK_WARM_IDLE="3", ILINK_WARM_POLL="0.2")
        with subprocess.Popen(["bash", HOOKS / "ilink-warm-wait.sh"], stdout=subprocess.PIPE,
                              env=env, text=True) as proc:
            for _ in range(100):
                if (self.root / "ilink-warm.json").exists():
                    break
                time.sleep(0.01)
            (self.root / "ilink-pending.json").write_text('{"msgs":[{}]}')
            self.assertEqual(proc.communicate(timeout=1)[0].strip(), "NEW_MESSAGES")
