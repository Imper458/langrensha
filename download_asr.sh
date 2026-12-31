#!/bin/bash
# Model card and license (Apache-2.0):
# https://huggingface.co/csukuangfj/sherpa-onnx-zipformer-ctc-small-zh-int8-2025-07-16
set -euo pipefail
cd "$(dirname "$0")"
name=sherpa-onnx-zipformer-ctc-small-zh-int8-2025-07-16
sha256=6a71c0cc442ba85ac1455ca23e4561e2a1ef18e55269a184a649d54e9cd0524c
mkdir -p models/asr
cd models/asr
valid() {
  shasum -a 256 -c - >/dev/null 2>&1 <<'HASHES'
32e5f17cc9a77d480f8d94bda97b7cc7a40965b6651b35385813f561a74129c8  model.int8.onnx
6fed8c6c248516f38e7faa19404b57413e8ce259f1cbc1fa4aebc86eac32fdfd  tokens.txt
HASHES
}
if valid; then
  echo "本地中文语音模型已就绪"
  exit 0
fi
echo "正在下载中文语音识别模型（约 50 MB）"
archive=$(mktemp ./asr.XXXXXXXX)
trap 'rm -f "$archive"' EXIT
curl --retry 3 --connect-timeout 15 --speed-time 60 --speed-limit 1000 -fsSL \
  "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$name.tar.bz2" -o "$archive"
echo "$sha256  $archive" | shasum -a 256 -c -
tar -xjf "$archive" --strip-components 1 "$name/model.int8.onnx" "$name/tokens.txt" "$name/test_wavs/0.wav"
valid
echo "本地中文语音模型已就绪"
