"""Offline integration: python tests/check_voice.py /path/to/test_wavs
Requires voice dependencies and SenseVoice model. Simulates iLink transport.
"""
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import wave

import pilk

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge"))
with tempfile.TemporaryDirectory() as temp:
    os.environ.update(ILINK_DATA_DIR=temp, ILINK_VOICE_MODE="local", ILINK_VOICE_LANG="auto")
    import ilink

    ilink.save_session({"bot_token": "test"})
    ilink.save_owner("owner")
    for lang in ["zh", "yue"]:
        pcm = Path(temp) / "voice.pcm"
        silk = Path(temp) / "voice.silk"
        with wave.open(str(Path(sys.argv[1]) / (lang + ".wav"))) as src:
            assert (src.getframerate(), src.getsampwidth(), src.getnchannels()) == (16000, 2, 1)
            pcm.write_bytes(src.readframes(src.getnframes()))
        pilk.encode(str(pcm), str(silk), pcm_rate=16000, tencent=True)
        key = os.urandom(16)
        encrypted = ilink._aes_ecb_encrypt(silk.read_bytes(), key)
        media = {"aes_key": base64.b64encode(key).decode(), "encrypt_query_param": "fake"}
        msg = {"from_user_id": "owner", "context_token": "fake", "message_id": lang,
               "message_type": 1, "item_list": [{"type": 3, "voice_item": {"media": media}}]}
        ilink.api = lambda *a, **kw: {"msgs": [msg]}
        ilink._http_get_range = lambda *a, **kw: (200, encrypted, len(encrypted), True)
        capture = io.StringIO()
        with contextlib.redirect_stdout(capture):
            assert ilink.cmd_poll() == 0
        voice = json.loads(capture.getvalue())["msgs"][0]
        assert voice.get("voice_lang") == lang and voice["text"], voice.get("voice_error")
        print(lang, voice["text"], voice["voice_elapsed_ms"], "ms")
