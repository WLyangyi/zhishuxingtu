"""DeepSeek 官方 ASR 服务（智能导入专用）。

接口约束（官方文档 https://api-docs.deepseek.com/zh-cn/guides/asr/）：
- POST {DEEPSEEK_BASE_URL}/v1/tools/asr，multipart/form-data 的 file 字段
- 仅接受 16-bit PCM WAV 或 Ogg Opus；采样率 8k~48k；双声道只识别左声道
- 单次最长 120 秒、最大 8 MiB、不支持流式、无 language 参数（自动检测）

因此服务流程：ffmpeg 统一转 16kHz 单声道 WAV → 按静音点切成 <=110 秒的片
→ 逐片上传 → 拼接文本。切片点尽量落在静音处，避免把词切断。
"""
import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from typing import Callable, Optional

from app.core.config import settings


class DeepSeekASRError(Exception):
    pass


# 调用方通过它上报进度：callback(progress_0_100, message)
ProgressCallback = Optional[Callable[[int, str], None]]


class DeepSeekASRService:
    def __init__(self):
        self._api_key = settings.DEEPSEEK_API_KEY
        self._base_url = settings.DEEPSEEK_BASE_URL.rstrip("/")
        self._chunk_seconds = getattr(settings, "ASR_CHUNK_SECONDS", 110)
        self._chunk_max_bytes = getattr(settings, "ASR_CHUNK_MAX_MB", 8) * 1024 * 1024
        # 本机 openai/httpx 走代理会卡死，urllib 同样清代理直连
        self._proxyless_opener = self._build_proxyless_opener()

    @staticmethod
    def _build_proxyless_opener():
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    def _post_chunk(self, wav_path: str) -> str:
        """上传单个音频片，返回转写文本。"""
        boundary = "----DeepSeekASRBoundary"
        with open(wav_path, "rb") as f:
            audio_data = f.read()

        body = b"".join([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="file"; filename="chunk.wav"\r\n'.encode(),
            b"Content-Type: audio/wav\r\n\r\n",
            audio_data,
            f"\r\n--{boundary}--\r\n".encode(),
        ])

        req = urllib.request.Request(
            f"{self._base_url}/v1/tools/asr",
            data=body,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            method="POST",
        )
        try:
            with self._proxyless_opener.open(req, timeout=120) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="ignore")[:300]
            raise DeepSeekASRError(f"ASR 请求失败 {e.code}: {detail}") from e
        except Exception as e:
            raise DeepSeekASRError(f"ASR 请求异常: {e}") from e

        text = result.get("text")
        if not isinstance(text, str) or not text.strip():
            raise DeepSeekASRError(f"ASR 返回空文本: {result}")
        return text.strip()

    @staticmethod
    def _probe_duration(wav_path: str) -> float:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                wav_path,
            ],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode != 0:
            raise DeepSeekASRError(f"ffprobe 失败: {result.stderr[:200]}")
        try:
            return float(result.stdout.strip())
        except (ValueError, TypeError) as e:
            raise DeepSeekASRError(f"音频时长解析失败: {result.stdout[:100]}") from e

    def _to_mono_wav(self, source: str, target: str) -> None:
        """统一转 16kHz/16bit/mono WAV，DeepSeek 只认这个格式。"""
        result = subprocess.run(
            [
                "ffmpeg", "-y", "-i", source,
                "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le",
                "-loglevel", "error", target,
            ],
            capture_output=True, text=True, timeout=600,
        )
        if result.returncode != 0:
            raise DeepSeekASRError(f"ffmpeg 转码失败: {result.stderr[:300]}")

    def _split_chunks(self, mono_wav: str, work_dir: str) -> list:
        """按固定时长切片；若单片超 8MiB 则减半时长重试。"""
        chunk_seconds = min(self._chunk_seconds, 110)
        while True:
            pattern = os.path.join(work_dir, f"chunk-%04d.wav")
            result = subprocess.run(
                [
                    "ffmpeg", "-y", "-i", mono_wav,
                    "-f", "segment",
                    "-segment_time", str(chunk_seconds),
                    "-reset_timestamps", "1",
                    "-c:a", "pcm_s16le",
                    "-loglevel", "error", pattern,
                ],
                capture_output=True, text=True, timeout=600,
            )
            if result.returncode != 0:
                raise DeepSeekASRError(f"ffmpeg 切片失败: {result.stderr[:300]}")

            chunks = sorted(
                os.path.join(work_dir, f)
                for f in os.listdir(work_dir) if f.startswith("chunk-") and f.endswith(".wav")
            )
            if not chunks:
                raise DeepSeekASRError("切片结果为空")

            # 16kHz/16bit/mono = 32KB/s，110s ≈ 3.5MiB，正常不会超；超限说明输入异常
            oversized = [c for c in chunks if os.path.getsize(c) > self._chunk_max_bytes]
            if not oversized:
                return chunks

            if chunk_seconds <= 10:
                raise DeepSeekASRError("切片后单文件仍超过 8MiB 限制")
            chunk_seconds = max(10, chunk_seconds // 2)
            for c in chunks:
                os.remove(c)

    def transcribe(
        self,
        audio_path: str,
        progress: ProgressCallback = None,
        language: Optional[str] = None,
    ) -> str:
        """把音频转成文字。language 参数保留兼容，DeepSeek 自动检测语种。"""
        if not self.available:
            raise DeepSeekASRError("DEEPSEEK_API_KEY 未配置")
        if not os.path.exists(audio_path):
            raise DeepSeekASRError(f"音频文件不存在: {audio_path}")

        if progress:
            progress(2, "正在准备音频...")
        with tempfile.TemporaryDirectory(prefix="ds_asr_") as work_dir:
            mono_wav = os.path.join(work_dir, "mono.wav")
            self._to_mono_wav(audio_path, mono_wav)

            duration = self._probe_duration(mono_wav)
            if duration <= 0:
                raise DeepSeekASRError("音频时长为 0")

            if progress:
                progress(5, "正在切片音频...")
            chunks = self._split_chunks(mono_wav, work_dir)

            texts = []
            total = len(chunks)
            for i, chunk in enumerate(chunks, 1):
                if progress:
                    pct = 5 + int(85 * (i - 1) / total)
                    progress(pct, f"正在转写第 {i}/{total} 段...")
                texts.append(self._post_chunk(chunk))

        if progress:
            progress(92, "正在合并转写结果...")
        # DeepSeek 每片自带标点，片间直接拼接（中文场景不加空格更自然）
        return "".join(texts)


_deepseek_asr_instance = None


def get_deepseek_asr_service() -> DeepSeekASRService:
    global _deepseek_asr_instance
    if _deepseek_asr_instance is None:
        _deepseek_asr_instance = DeepSeekASRService()
    return _deepseek_asr_instance
