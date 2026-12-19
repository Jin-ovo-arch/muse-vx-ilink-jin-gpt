#!/usr/bin/env bash
# 金-gpt · explicit, one-time setup. No installer is called during polling.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
model=${ILINK_VOICE_MODEL:-"$PWD/models/sensevoice"}
mkdir -p "$model"
tmp=$(mktemp -d "$model/.install.XXXXXX")
trap 'rm -f "$tmp/model.int8.onnx" "$tmp/tokens.txt"; rmdir "$tmp"' EXIT
base=https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main
fetch() {
  local name=$1 hash=$2
  if ! echo "$hash  $model/$name" | sha256sum -c --status 2>/dev/null; then
    curl --proto '=https' --proto-redir '=https' --retry 2 --connect-timeout 15 -fL "$base/$name" -o "$tmp/$name"
    echo "$hash  $tmp/$name" | sha256sum -c -
    mv "$tmp/$name" "$model/$name"
  fi
}
venv/bin/python -m pip install -r requirements-voice.txt
fetch model.int8.onnx c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51
fetch tokens.txt f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc
venv/bin/python -c 'import numpy, pilk, sherpa_onnx'
echo "VOICE_READY $model"
