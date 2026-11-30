# -*- coding: utf-8 -*-
"""ASR 层验证脚本（只读，不修改任何业务数据）。

用法：
    cd backend
    .venv\\Scripts\\python.exe scripts/verify_asr.py                    # 用内置测试音频（DeepSeek TTS 合成）
    .venv\\Scripts\\python.exe scripts/verify_asr.py my_audio.mp3      # 用自己的音频
    .venv\\Scripts\\python.exe scripts/verify_asr.py --only deepseek my_audio.mp3
    .venv\\Scripts\\python.exe scripts/verify_asr.py --only sensevoice my_audio.mp3
"""
import json
import os
import shutil
import sys
import tempfile
import urllib.request

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

# DeepSeek 直连，不走代理（本机 SDK 走代理会卡死）
for _key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(_key, None)

from app.core.config import settings
from app.services.asr_service import get_asr_service
from app.services.deepseek_asr_service import get_deepseek_asr_service
from app.services.sensevoice_service import get_sensevoice_service

DEMO_TEXT = (
    "我们今天来讲一下 redis 缓存。"
    "redis 是一个高性能的 key value 数据库，它可以用来做 session 共享和分布式锁。"
)


def synth_demo(target: str) -> None:
    """用 DeepSeek TTS 合成一段含技术英文词的测试音频。"""
    payload = json.dumps({"text": DEMO_TEXT, "voice_id": "stella", "format": "wav"}).encode("utf-8")
    url = settings.DEEPSEEK_BASE_URL.rstrip("/") + "/v1/tools/tts"
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {settings.DEEPSEEK_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=120) as response, open(target, "wb") as f:
        f.write(response.read())


def show_progress(percent: int, message: str) -> None:
    print(f"  [{percent:3d}%] {message}")


def main() -> int:
    args = sys.argv[1:]
    only = None
    if "--only" in args:
        index = args.index("--only")
        if index + 1 >= len(args):
            print("--only 后需要跟 deepseek 或 sensevoice")
            return 2
        only = args[index + 1]
        del args[index:index + 2]
        if only not in ("deepseek", "sensevoice"):
            print("--only 只接受 deepseek 或 sensevoice")
            return 2

    work_dir = None
    if args:
        audio_path = os.path.abspath(args[0])
        if not os.path.exists(audio_path):
            print(f"音频文件不存在: {audio_path}")
            return 2
    else:
        work_dir = tempfile.mkdtemp(prefix="asr_verify_")
        audio_path = os.path.join(work_dir, "demo.wav")
        print("未指定音频，正在用 DeepSeek TTS 合成测试音频...")
        try:
            synth_demo(audio_path)
        except Exception as e:
            print(f"合成失败: {e}")
            return 1
        print(f"测试文本: {DEMO_TEXT}")

    print(f"\n音频文件: {audio_path}")
    print("=" * 60)

    engines = (
        [("DeepSeek", get_deepseek_asr_service()), ("SenseVoice", get_sensevoice_service())]
        if only is None
        else [("DeepSeek" if only == "deepseek" else "SenseVoice",
               get_deepseek_asr_service() if only == "deepseek" else get_sensevoice_service())]
    )

    try:
        for name, service in engines:
            print(f"\n【{name}】available={service.available}")
            try:
                text = service.transcribe(audio_path, progress=show_progress)
                print(f"结果: {text}")
            except Exception as e:
                print(f"失败: {e}")

        if only is None:
            print("\n" + "=" * 60)
            print("【统一门面 ASRService（主用 DeepSeek，失败自动降级）】")
            try:
                print(f"结果: {get_asr_service().transcribe(audio_path, progress=show_progress)}")
            except Exception as e:
                print(f"失败: {e}")
    finally:
        if work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
