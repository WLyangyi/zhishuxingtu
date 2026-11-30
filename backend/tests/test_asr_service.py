# -*- coding: utf-8 -*-
"""ASR 服务编排测试（TDD）：SenseVoice 主用、DeepSeek 兜底。"""
import pytest

from app.services.asr_service import ASRService


class FakeEngine:
    def __init__(self, name, fail=False):
        self.name = name
        self.fail = fail
        self.calls = []

    def transcribe(self, audio_path, progress=None, language=None):
        self.calls.append(audio_path)
        if self.fail:
            raise RuntimeError(f"{self.name} 失败")
        return f"{self.name} 的转写结果"


class TestProviderOrder:
    """行为6：DeepSeek 主用，失败自动降级 SenseVoice。"""

    def test_deepseek_primary_when_configured(self, monkeypatch):
        from app.services import asr_service as module

        sensevoice = FakeEngine("sensevoice")
        deepseek = FakeEngine("deepseek")
        monkeypatch.setattr(module, "get_sensevoice_service", lambda: sensevoice)
        monkeypatch.setattr(module, "get_deepseek_asr_service", lambda: deepseek)

        service = ASRService()
        monkeypatch.setattr(service, "_provider", "deepseek")

        assert service.transcribe("a.wav") == "deepseek 的转写结果"
        assert deepseek.calls == ["a.wav"]
        assert sensevoice.calls == []

    def test_falls_back_to_sensevoice_when_deepseek_fails(self, monkeypatch):
        from app.services import asr_service as module

        sensevoice = FakeEngine("sensevoice")
        deepseek = FakeEngine("deepseek", fail=True)
        monkeypatch.setattr(module, "get_sensevoice_service", lambda: sensevoice)
        monkeypatch.setattr(module, "get_deepseek_asr_service", lambda: deepseek)

        service = ASRService()
        monkeypatch.setattr(service, "_provider", "deepseek")

        assert service.transcribe("a.wav") == "sensevoice 的转写结果"
        assert deepseek.calls == ["a.wav"]
        assert sensevoice.calls == ["a.wav"]

    def test_default_provider_is_deepseek(self):
        from app.core.config import settings
        assert settings.ASR_PROVIDER == "deepseek"


class TestSilenceChunking:
    """行为7：长音频按静音点切片，进度逐段上报。"""

    def test_splits_audio_at_silence_boundaries(self, tmp_path, monkeypatch):
        """切片点应当落在静音区间内，不切断语音。"""
        from app.services.sensevoice_service import get_sensevoice_service

        service = get_sensevoice_service()
        # mock silencedetect 输出：静音在 2.0-3.0s（第2秒后）
        silence_output = (
            "silence_start: 2.0\n"
            "silence_end: 3.0 | silence_duration: 1.0\n"
            "silence_start: 5.0\n"
            "silence_end: 6.0 | silence_duration: 1.0\n"
        )
        monkeypatch.setattr(service, "_detect_silences", lambda path: [(2.0, 3.0), (5.0, 6.0)])

        # 目标切 4 秒一段，应优先选靠近 4s 的静音点 (5.0-6.0)
        boundaries = service.plan_chunks(
            duration=10.0, target_seconds=4.0, silences=[(2.0, 3.0), (5.0, 6.0)]
        )
        assert boundaries == [(0.0, 5.5), (5.5, 10.0)]

    def test_progress_reports_each_chunk(self, monkeypatch, tmp_path):
        """转写多段时，进度回调应逐段上报且递增。"""
        from app.services.sensevoice_service import SenseVoiceService

        class FakeStream:
            def accept_waveform(self, rate, samples):
                pass

            @property
            def result(self):
                class R:
                    text = "文本"
                return R()

        class FakeRecognizer:
            def create_stream(self):
                return FakeStream()

            def decode_stream(self, stream):
                pass

        service = SenseVoiceService()
        progress_calls = []
        audio = tmp_path / "fake.wav"
        import wave
        import shutil
        with wave.open(str(audio), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\x00\x00" * 16000 * 3)

        # 只 mock 系统边界：模型加载、静音检测、ffmpeg 转码；识别用假 recognizer
        service._recognizer = FakeRecognizer()
        monkeypatch.setattr(service, "_load", lambda: None)
        monkeypatch.setattr(service, "_detect_silences", lambda path: [])
        monkeypatch.setattr(service, "_to_mono_wav", lambda src, dst: shutil.copy(src, dst))

        # 用短 target 强制切多段（3 秒 / 1 秒 = 3 段）
        monkeypatch.setattr("app.services.sensevoice_service.settings.SENSEVOICE_CHUNK_SECONDS", 1)

        result = service.transcribe(str(audio), progress=lambda p, m: progress_calls.append((p, m)))

        assert result == "文本文本文本"
        chunk_progress = [c for c in progress_calls if "段" in c[1]]
        assert len(chunk_progress) >= 3
        assert [c[0] for c in chunk_progress] == sorted(c[0] for c in chunk_progress)
