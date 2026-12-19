**[简体中文](README.md) | [English](README.en.md)**

# muse-vx-ilink · V2 Cloud-Resident, Low-Latency & Voice Edition

Original author: Douyin @一只阿风 · [upstream 30110b9](https://github.com/Afeng-ovo/muse-vx-ilink/tree/30110b91bd73ded06bd5bb98a5e1d6651105484f)
**Optimized by gpt6.3** · Original MIT license retained.

WeChat ClawBot ↔ iLink long polling ↔ Muse Hook ↔ your existing Muse assistant. You need WeChat with ClawBot enabled.

**For V2 installation, read [V2.md](V2.md) first** (Chinese). V2 adds an independent resident receiver with reconnect/restart recovery, so messages keep flowing after you close the Muse app or turn off your phone's VPN. The bound owner can send 「桥测试」 alone to verify the connection directly.

## Never installed the original?

Send this line to your Muse:

```
帮我用muse-vx-ilink-jin-gpt把微信接入你，github仓库链接：https://github.com/Jin-ovo-arch/muse-vx-ilink-jin-gpt
```

Muse handles the rest: dependencies, QR code, binding, driver, verification. You only do two things: **scan the QR code**, then **send the bot its first message** to finish binding. Requires WeChat ClawBot enabled (Me → Settings → Plugins → WeChat ClawBot).

## Already running the original version?

Download `muse-vx-ilink-jin-gpt.zip` from this repository's file list and give the **entire archive** to the Muse that currently runs your WeChat bridge, together with the message below. Sending only the original author's link will reinstall the old version.

> Please upgrade my existing WeChat bridge using the attached "gpt6.3" edition. Read SECURITY.md and SKILL.md first, keep the existing Hook and Muse assistant. Back up the original program and configuration, preserve data, owner binding, cursor and queue, verify offline first, and switch only after the old bridge stops sending/receiving. Update the worker reply contract and warm-wait script, enable local Mandarin and Cantonese recognition. Check whether the model can be installed in the current environment; if not, say so explicitly. Never post credentials in chat. Verify text, burst messages, voice, and scheduled reminders separately, record actual timings, and roll back on failure.

See [SKILL.md](SKILL.md) for installation and rollback steps, and [SECURITY.md](SECURITY.md) for permissions, network access, and model provenance.

## Send/receive latency optimizations

- The "typing" indicator used to wait on a ticket and a network request. It is now fired asynchronously, capped at 3 seconds, and does not occupy the Hook's output or locks. Disable it with `ILINK_TYPING=0`.
- Warm standby checks went from every 5 seconds to 0.2 seconds by default, with a heartbeat written every 2 seconds. It exits after 180 seconds idle or 1800 seconds total; the original environment variables still apply. This only checks local files and does not increase WeChat polling frequency.
- At install time, set the Hook scheduling interval to 1 second where the platform allows it. Long polling returns immediately when a message arrives; a mutex prevents concurrent polling. If the platform minimum is 5 seconds, keep 5 seconds.
- New `claim` and `reply` commands. Claiming hides context credentials; replying automatically checks for follow-up messages from the same sender, reuses the idempotency key, and cleans the processing queue on success. Short questions no longer wait a fixed delay to collect burst messages. The original `send` and `proactive` commands remain.
- Per-request network timeout for normal replies dropped from 40s to 12s, and the wait before retrying after a network error dropped from 5s to 0.35s, reusing the same client_id. HTTP errors and explicit application rejections are not retried automatically. On very slow networks, errors surface earlier.
- Restored the original's missing contact read/write and rollback helper functions, fixed a venv symlink misjudgment. Contacts are merged incrementally so concurrent typing indicators cannot overwrite a new session.

### Reproducible local results

| Simulated condition (one run each) | Upstream Hook | Optimized |
|---|---:|---:|
| Message returned immediately, typing indicator takes 2s, start to wake | 2.191s | 0.175s |
| Warm-standby marker written ~50ms before delivery, until queue discovered | 4.982s | 0.147s |

The two rows are different scenarios and cannot be added together. No real WeChat or Muse connection was involved. Model generation, platform scheduling, and network may still dominate. Run from the repo root:

```bash
python3 -m unittest discover -s tests -v
python3 tests/benchmark.py
# For comparison, append the path of the original examples/muse-hook
```

`reply` prints `before_send_ms` (getupdates return to send start, including transcription, queueing, and Muse processing) and `send_ms` (the send call, including retries and bookkeeping) to stderr. It excludes the time from user send to getupdates return and the WeChat client echo. Never paste login credentials or chat content.

## Voice and dialects

By default, WeChat's own transcript is used directly and no audio is downloaded for it. When there is no transcript, the audio is downloaded and recognized locally. If WeChat mistranscribes a dialect, set `ILINK_VOICE_MODE=local` to force local recognition first; on failure the WeChat transcript is still kept. No third-party transcription API is ever called.

In the installed bridge directory, with the original venv present, first read the [model license](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/blob/main/LICENSE), then run:

```bash
bash setup-voice.sh
```

- Only installation needs access to the Python package index, Hugging Face, and its model file storage. The model is about 229 MiB and lives in `models/sensevoice/` under the bridge directory by default. On restricted networks, download `model.int8.onnx` and `tokens.txt` from the [same model repo](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/tree/main) in an environment that can reach it, place them in that directory, and re-run the script to verify. If you customize `ILINK_VOICE_MODEL`, use the same absolute path for both installation and runtime.
- Python 3.10+, verified on Linux x86_64 / Python 3.12. pilk may need a compiler and Python development headers. If the system has gcc but no clang, use `CC=gcc LDSHARED="gcc -shared" bash setup-voice.sh`.
- `ILINK_VOICE_MODE=auto` is the default; `local` prefers local recognition; `off` disables local ASR. For Cantonese only, `ILINK_VOICE_LANG=yue`; for mixed Mandarin/Cantonese keep `auto`. These variables must be exported in the Hook.
- Mandarin and Cantonese are the focus; other dialects carry no accuracy guarantee. Local input accepts WeChat SILK or mono 16kHz 16-bit PCM WAV, up to 4 MiB / 90 seconds. Each inference times out at 15 seconds, with a shared 25-second transcription budget per batch. If the model is missing or transcription fails, the usable audio and an error marker are preserved. Voice replies are still sent as text.
- Retest from the source root with `ILINK_VOICE_MODEL="$PWD/bridge/models/sensevoice" bridge/venv/bin/python tests/check_voice.py /path/to/test_wavs`. Test audio is zh.wav and yue.wav from the model repo's test_wavs. The test encodes to Tencent SILK, simulates encrypted media download, and runs real transcription. Two ~5-second clips took about 3.1s and 3.3s on the test machine including cold start. Recognition can have homophone errors; confirm important details.
