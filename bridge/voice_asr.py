"""金-gpt · Local WeChat SILK / mono WAV transcription. No network access.

Run separately from poll to bound inference time and isolate native decoders.
Only the JSON result is sent to stdout.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import wave

RATE = 16000
SECONDS = 90


def samples(path):
    import numpy as np

    if not 0 < path.stat().st_size <= 4 * 1024 * 1024:
        raise ValueError("size")
    with path.open("rb") as src:
        header = src.read(12)
    if header.startswith((b"\x02#!SILK_V3", b"#!SILK_V3")):
        import pilk

        with tempfile.TemporaryDirectory() as directory:
            raw = Path(directory) / "voice.pcm"
            pilk.decode(str(path), str(raw), pcm_rate=RATE)
            if raw.stat().st_size > 2 * RATE * SECONDS:
                raise ValueError("duration")
            pcm = raw.read_bytes()
    elif header.startswith(b"RIFF"):
        with wave.open(str(path), "rb") as src:
            if (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (1, 2, RATE):
                raise ValueError("format")
            pcm = src.readframes(RATE * SECONDS + 1)
    else:
        raise ValueError("format")
    if not 0 < len(pcm) <= 2 * RATE * SECONDS:
        raise ValueError("duration")
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768


def recognize(path):
    import sherpa_onnx

    lang = os.getenv("ILINK_VOICE_LANG", "auto")
    if lang not in ("auto", "zh", "yue", "en", "ja", "ko"):
        raise ValueError("lang")
    root = Path(os.getenv("ILINK_VOICE_MODEL") or Path(__file__).parent / "models" / "sensevoice")
    audio = samples(path)
    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(root / "model.int8.onnx"), tokens=str(root / "tokens.txt"),
        num_threads=2, language="" if lang == "auto" else lang, use_itn=True)
    stream = recognizer.create_stream()
    stream.accept_waveform(RATE, audio)
    recognizer.decode_stream(stream)
    return {"text": stream.result.text.strip(), "lang": stream.result.lang.strip("<|>")}


if __name__ == "__main__":
    try:
        print(json.dumps(recognize(Path(sys.argv[1])), ensure_ascii=False))
    except Exception as exc:
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(1)
