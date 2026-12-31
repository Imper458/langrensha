"""Stateless, offline Mandarin recognition for 16 kHz mono signed little-endian PCM."""

from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
import re
from threading import Lock

_MODEL = Path(__file__).resolve().parents[1] / "models" / "asr"
_RATE = 16_000
_LOCK = Lock()
_SEATS = {word: str(i) for i, word in enumerate("一 二 三 四 五 六 七 八 九 十 十一 十二".split(), 1)}
_SEATS["两"] = "2"


def available() -> bool:
    """Discovery only. Loading the native model is deferred until the first voice turn."""
    try:
        return (
            (_MODEL / "model.int8.onnx").stat().st_size == 62_666_860
            and (_MODEL / "tokens.txt").stat().st_size == 13_366
            and find_spec("sherpa_onnx") is not None
            and find_spec("numpy") is not None
        )
    except OSError:
        return False


@lru_cache(maxsize=1)
def _recognizer():
    import sherpa_onnx

    return sherpa_onnx.OfflineRecognizer.from_zipformer_ctc(
        model=str(_MODEL / "model.int8.onnx"),
        tokens=str(_MODEL / "tokens.txt"),
        num_threads=2,
        sample_rate=_RATE,
    )


def _normalize(text: str) -> str:
    # Only normalize seat numbers and the terminal hand-off command.
    text = re.sub(
        r"(?<![零一二三四五六七八九十百])(十[一二]|[一二两三四五六七八九十])(?=号)",
        lambda match: _SEATS[match[1]],
        text.strip(),
    )
    return re.sub(r"过[卖脉買买]麦?$", "过麦", text)


def transcribe(pcm: bytes) -> str:
    if not pcm or len(pcm) % 2 or len(pcm) > _RATE * 2 * 90:
        raise ValueError("录音需要 16 kHz 单声道 16 位 PCM，最长 90 秒。")
    if not available():
        raise RuntimeError("本地中文识别模型不可用，请运行 download_asr.sh 并检查依赖。")

    import numpy as np

    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    if len(samples) < _RATE // 10 or np.max(np.abs(samples)) < 0.001:
        return ""

    # No stream is shared across requests. Serialize inference on the CPU model.
    parts = []
    with _LOCK:
        model = _recognizer()
        while len(samples):
            end = len(samples)
            if end > 15 * _RATE:
                # Long captures from alternative clients split at the quietest 50 ms.
                window = _RATE // 20
                energy = np.square(samples[11 * _RATE:14 * _RATE]).reshape(-1, window).mean(axis=1)
                end = 11 * _RATE + int(energy.argmin()) * window + window // 2
            stream = model.create_stream()
            stream.accept_waveform(_RATE, np.pad(samples[:end], _RATE // 10))
            model.decode_stream(stream)
            parts.append(stream.result.text)
            samples = samples[end:]
    return _normalize("".join(parts))
