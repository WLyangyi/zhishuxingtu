"""SenseVoice 本地 ASR 兜底（sherpa-onnx int8，纯 CPU，不依赖 torch）。

模型放在 data/asr_models/sensevoice/（model.int8.onnx + tokens.txt），
可从 https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17 下载。

注意：SenseVoiceSmall 对技术专有名词（如 redis）会按发音猜拼写，中文场景兜底可用。
"""
import os
import subprocess
import tempfile
import wave
from typing import Callable, Optional

import numpy as np

from app.core.config import settings


class SenseVoiceError(Exception):
    pass


ProgressCallback = Optional[Callable[[int, str], None]]


class SenseVoiceService:
    def __init__(self):
        self._model_dir = getattr(settings, "SENSEVOICE_MODEL_DIR", "./data/asr_models/sensevoice")
        if not os.path.isabs(self._model_dir):
            self._model_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(__file__))), self._model_dir
            )
        self._recognizer = None
        self._failed = False

    @property
    def available(self) -> bool:
        return (
            os.path.exists(os.path.join(self._model_dir, "model.int8.onnx"))
            and os.path.exists(os.path.join(self._model_dir, "tokens.txt"))
            and not self._failed
        )

    def _load(self):
        if self._recognizer is not None:
            return
        try:
            import sherpa_onnx
        except ImportError as e:
            self._failed = True
            raise SenseVoiceError("sherpa-onnx 未安装，无法使用 SenseVoice 兜底") from e
        try:
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=os.path.join(self._model_dir, "model.int8.onnx"),
                tokens=os.path.join(self._model_dir, "tokens.txt"),
                num_threads=2,
                use_itn=True,
                language="auto",
                debug=False,
            )
        except Exception as e:
            self._failed = True
            raise SenseVoiceError(f"SenseVoice 模型加载失败: {e}") from e

    @staticmethod
    def _to_mono_wav(source: str, target: str) -> None:
        result = subprocess.run(
            ["ffmpeg", "-y", "-i", source, "-ar", "16000", "-ac", "1",
             "-c:a", "pcm_s16le", "-loglevel", "error", target],
            capture_output=True, text=True, timeout=600,
        )
        if result.returncode != 0:
            raise SenseVoiceError(f"ffmpeg 转码失败: {result.stderr[:300]}")

    def _detect_silences(self, wav_path: str) -> list:
        """边界：用 ffmpeg silencedetect 找静音区间 [(start, end), ...]。可被测试替换。"""
        result = subprocess.run(
            ["ffmpeg", "-i", wav_path, "-af",
             "silencedetect=noise=-35dB:d=0.4", "-f", "null", "-"],
            capture_output=True, text=True, timeout=600,
        )
        silences = []
        start = None
        for line in result.stderr.splitlines():
            if "silence_start:" in line:
                start = float(line.split("silence_start:")[1].strip())
            elif "silence_end:" in line and start is not None:
                end = float(line.split("silence_end:")[1].split("|")[0].strip())
                silences.append((start, end))
                start = None
        return silences

    def plan_chunks(self, duration: float, target_seconds: float, silences=None) -> list:
        """按静音点规划切片边界，返回 [(start, end), ...]。

        从 0 开始每 target_seconds 找最近的静音段，取其中点作为切点，
        尽量不切断语音；找不到静音则按固定时长硬切。
        """
        silences = silences if silences is not None else getattr(self, "_pending_silences", [])
        boundaries = []
        cursor = 0.0
        while cursor < duration:
            remaining = duration - cursor
            # 剩余不足 1.5 段时，直接收尾，避免产生极短碎片
            if remaining <= target_seconds * 1.5:
                boundaries.append((cursor, duration))
                break
            target = cursor + target_seconds
            # 找 >= target 且最近的可 Accept 静音点（宁可稍长，不提前切断语音）
            best = None
            best_dist = float("inf")
            for start, end in silences:
                midpoint = (start + end) / 2
                if target <= midpoint <= cursor + target_seconds * 1.5:
                    dist = midpoint - target
                    if dist < best_dist:
                        best_dist = dist
                        best = midpoint
            cut = best if best is not None else target
            boundaries.append((cursor, cut))
            cursor = cut
        return boundaries

    def _recognize_chunk(self, samples) -> str:
        """识别单个音频片（samples 为该片的 float32 数组）。"""
        stream = self._recognizer.create_stream()
        stream.accept_waveform(16000, samples.tolist())
        self._recognizer.decode_stream(stream)
        return stream.result.text

    def transcribe(
        self,
        audio_path: str,
        progress: ProgressCallback = None,
        language: Optional[str] = None,
    ) -> str:
        if progress:
            progress(5, "正在加载本地识别模型...")
        self._load()
        if not os.path.exists(audio_path):
            raise SenseVoiceError(f"音频文件不存在: {audio_path}")

        target_seconds = getattr(settings, "SENSEVOICE_CHUNK_SECONDS", 300)

        with tempfile.TemporaryDirectory(prefix="sv_asr_") as work_dir:
            if progress:
                progress(10, "正在准备音频...")
            mono_wav = os.path.join(work_dir, "mono.wav")
            self._to_mono_wav(audio_path, mono_wav)

            if progress:
                progress(15, "正在分析静音点...")
            self._pending_silences = self._detect_silences(mono_wav)

            with wave.open(mono_wav) as w:
                rate = w.getframerate()
                samples = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            audio = samples.astype(np.float32) / 32768.0
            duration = len(audio) / rate

            boundaries = self.plan_chunks(duration, target_seconds)
            total = len(boundaries)
            texts = []
            for i, (start, end) in enumerate(boundaries, 1):
                if progress:
                    pct = 15 + int(75 * (i - 1) / total)
                    progress(pct, f"正在本地转录第 {i}/{total} 段...")
                chunk = audio[int(start * rate):int(end * rate)]
                text = self._recognize_chunk(chunk)
                if text and text.strip():
                    texts.append(text.strip())

        if not texts:
            raise SenseVoiceError("SenseVoice 转录结果为空")
        if progress:
            progress(92, "本地转录完成...")
        return "".join(texts)


_sensevoice_instance = None


def get_sensevoice_service() -> SenseVoiceService:
    global _sensevoice_instance
    if _sensevoice_instance is None:
        _sensevoice_instance = SenseVoiceService()
    return _sensevoice_instance
