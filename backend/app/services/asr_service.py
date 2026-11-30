"""智能导入统一 ASR 入口：DeepSeek 主用 + SenseVoice 本地兜底。

调用方只依赖 transcribe()，不感知底层引擎。DeepSeek 失败（429/503/超时/格式问题）
时自动降级到本地 SenseVoice，保证导入流程不中断。
"""
import logging
from typing import Callable, Optional

from app.core.config import settings
from app.services.deepseek_asr_service import get_deepseek_asr_service
from app.services.sensevoice_service import get_sensevoice_service

logger = logging.getLogger(__name__)

ProgressCallback = Optional[Callable[[int, str], None]]


class ASRError(Exception):
    pass


class ASRService:
    def __init__(self):
        self._provider = str(getattr(settings, "ASR_PROVIDER", "deepseek")).strip().lower()
        if self._provider not in ("deepseek", "sensevoice"):
            logger.warning("非法 ASR_PROVIDER=%s，回退 deepseek", self._provider)
            self._provider = "deepseek"
        self._fallback_enabled = bool(getattr(settings, "ASR_FALLBACK_ENABLED", True))

    def transcribe(
        self,
        audio_path: str,
        progress: ProgressCallback = None,
        language: Optional[str] = None,
    ) -> str:
        primary, fallback = (
            (get_deepseek_asr_service(), get_sensevoice_service())
            if self._provider == "deepseek"
            else (get_sensevoice_service(), get_deepseek_asr_service())
        )

        try:
            return primary.transcribe(audio_path, progress=progress, language=language)
        except Exception as e:
            logger.warning("主 ASR(%s) 失败: %s", self._provider, e)
            if not self._fallback_enabled:
                raise ASRError(f"语音转文字失败: {e}") from e
            if progress:
                progress(10, f"云端转录失败，切换本地识别...")
            try:
                return fallback.transcribe(audio_path, progress=progress, language=language)
            except Exception as fallback_error:
                logger.error("兜底 ASR 也失败: %s", fallback_error)
                raise ASRError(
                    f"语音转文字失败（主: {e}；兜底: {fallback_error}）"
                ) from fallback_error


_asr_instance = None


def get_asr_service() -> ASRService:
    global _asr_instance
    if _asr_instance is None:
        _asr_instance = ASRService()
    return _asr_instance
