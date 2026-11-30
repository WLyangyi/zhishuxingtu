"""抖音链接解析服务（智能导入专用）。

职责：把用户粘贴的抖音分享口令 / 短链 / 长链，解析成可直接下载的音频文件。
流程（参考 intro0520/chubbyskills、ychenfen/douyin-transcript-public）：
  1. 从分享文本抠出 URL
  2. 短链跟随重定向拿 video_id
  3. iesdouyin 分享页（iPhone UA）解析 window._ROUTER_DATA，playwm→play 去水印
  4. 蜘蛛壳（风控）→ 回退 yt-dlp + 浏览器 cookie
  5. 下载视频 → ffmpeg 提取 16kHz 单声道音频

网络与文件系统在边界处可替换，便于测试。
"""
import os
import re
import subprocess
import tempfile
import logging
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)


class DouyinResolveError(Exception):
    pass


# 移动端 iPhone UA —— iesdouyin 分享页必须用它，PC UA 会返回蜘蛛壳
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

# 匹配 http(s) 链接，容忍口令里的中文和符号
_URL_PATTERN = re.compile(r"https?://[^\s，。；、\"'<>（）()]+", re.IGNORECASE)
_DOUYIN_DOMAINS = ("v.douyin.com", "douyin.com", "iesdouyin.com")


class DouyinService:
    def __init__(self):
        self._cookie_from_browser = getattr(settings, "YTDLP_COOKIES_FROM_BROWSER", "")
        self._cookie_file = getattr(settings, "YTDLP_COOKIES_FILE", "")

    def extract_url(self, text: str) -> str:
        """行为1：从抖音分享口令 / 纯链接中抠出 URL；非抖音文本抛错。"""
        if not text or not isinstance(text, str):
            raise DouyinResolveError("请输入抖音分享口令或链接")
        text = text.strip()
        match = _URL_PATTERN.search(text)
        url = match.group(0).rstrip(".,;)") if match else text

        if any(domain in url for domain in _DOUYIN_DOMAINS):
            return url
        raise DouyinResolveError("未找到抖音链接，请粘贴抖音分享口令或链接")

    def _fetch_redirects(self, url: str) -> list:
        """网络边界：跟随短链跳转，返回所有 Location 响应头。可被测试替换。"""
        import urllib.error
        import urllib.request

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        locations = []
        current = url
        for _ in range(5):
            try:
                response = opener.open(
                    urllib.request.Request(current, headers={"User-Agent": MOBILE_UA}),
                    timeout=15,
                )
                final_url = response.geturl()
                response.close()
                if final_url == current:
                    break
                current = final_url
                locations.append(("location", final_url))
            except Exception:
                break
        return locations

    def resolve_video_id(self, url: str) -> str:
        """行为2：短链/长链 → 抖音 video_id。"""
        # 长链直接正则提取，无需网络
        match = re.search(r"/video/(\d+)", url)
        if match:
            return match.group(1)

        # 短链：跟随重定向后的 Location 里找 /video/<id>
        if "v.douyin.com" in url:
            for name, value in self._fetch_redirects(url):
                if name.lower() == "location":
                    match = re.search(r"/video/(\d+)", value)
                    if match:
                        return match.group(1)
        raise DouyinResolveError("无法从链接中提取视频 ID，链接可能已失效")

    def parse_share_page(self, html: str) -> dict:
        """行为3：从 iesdouyin 分享页提取标题和无水印播放地址。

        风控时页面是蜘蛛壳（无 _ROUTER_DATA），抛 DouyinResolveError 交给上层回退。
        """
        match = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*;", html, re.DOTALL)
        if not match:
            # 有些页面结尾没有分号，宽松再试一次
            match = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.*\})", html, re.DOTALL)
        if not match:
            raise DouyinResolveError("分享页未包含视频数据，可能已被风控或链接失效")

        import json

        try:
            data = json.loads(match.group(1))
            item = data["loaderData"]["video_(id)/page"]["videoInfoRes"]["item_list"][0]
            title = item.get("desc") or "抖音视频"
            play_urls = item["video"]["play_addr"]["url_list"]
            if not play_urls:
                raise KeyError("url_list 为空")
            play_url = play_urls[0].replace("playwm", "play")
            return {"title": title, "play_url": play_url}
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise DouyinResolveError(f"分享页解析失败，可能已被风控或链接失效: {exc}") from exc

    def parse_aweme_detail(self, data: dict) -> dict:
        """从浏览器拦截的 aweme/detail API 响应提取标题、时长、无水印播放地址。"""
        aweme = data.get("aweme_detail") if isinstance(data, dict) else None
        if not aweme:
            raise DouyinResolveError("视频详情为空，链接可能已失效")
        try:
            title = aweme.get("desc") or "抖音视频"
            duration = aweme.get("duration", 0) or 0
            urls = aweme["video"]["play_addr"]["url_list"]
            if not urls:
                raise KeyError("url_list 为空")
            play_url = urls[0].replace("playwm", "play")
            return {"title": title, "duration": duration, "play_url": play_url}
        except (KeyError, TypeError, IndexError) as exc:
            raise DouyinResolveError(f"视频详情解析失败: {exc}") from exc

    def _fetch_detail_via_browser(self, canonical_url: str) -> dict:
        """用系统 Edge 无头浏览器打开视频页，拦截 aweme/detail API 响应。

        JS 会自动完成签名并生成 s_v_web_id，绕过 iesdouyin 空壳和 yt-dlp cookie 难题。
        """
        from playwright.sync_api import sync_playwright

        captured = {}
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 720})

                def on_response(response):
                    if "/aweme/v1/web/aweme/detail/" in response.url and response.status == 200:
                        try:
                            data = response.json()
                            if data.get("aweme_detail") and not captured:
                                captured.update(data)
                        except Exception:
                            pass

                page.on("response", on_response)
                page.goto(canonical_url, wait_until="domcontentloaded", timeout=45000)
                # 等 API 响应（最多 15 秒，每 0.5 秒检查一次）
                for _ in range(30):
                    if captured:
                        break
                    page.wait_for_timeout(500)
            finally:
                browser.close()

        if not captured:
            raise DouyinResolveError("浏览器未获取到视频详情，页面结构可能已变化")
        return self.parse_aweme_detail(captured)

    def _fetch_share_page(self, video_id: str) -> str:
        """网络边界：抓 iesdouyin 分享页 HTML。可被测试替换。"""
        import urllib.request

        url = f"https://www.iesdouyin.com/share/video/{video_id}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        request = urllib.request.Request(url, headers={"User-Agent": MOBILE_UA})
        with opener.open(request, timeout=30) as response:
            return response.read().decode("utf-8", errors="ignore")

    def _download_video(self, play_url: str, target_path: str) -> str:
        """网络边界：从 CDN 下载无水印视频到 target_path。可被测试替换。"""
        import urllib.request

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        request = urllib.request.Request(
            play_url,
            headers={"User-Agent": MOBILE_UA, "Referer": "https://www.douyin.com/"},
        )
        with opener.open(request, timeout=300) as response, open(target_path, "wb") as f:
            f.write(response.read())
        return target_path

    def _extract_audio(self, video_path: str, output_dir: str) -> str:
        """边界：ffmpeg 提 16kHz 单声道 WAV。可被测试替换。"""
        audio_path = os.path.join(output_dir, "audio.wav")
        result = subprocess.run(
            ["ffmpeg", "-y", "-i", video_path, "-vn", "-ar", "16000", "-ac", "1",
             "-c:a", "pcm_s16le", "-loglevel", "error", audio_path],
            capture_output=True, text=True, timeout=600,
        )
        if result.returncode != 0:
            raise DouyinResolveError(f"提取音频失败: {result.stderr[:300]}")
        return audio_path

    def _download_with_ytdlp(self, url: str, output_dir: str) -> tuple:
        """边界：yt-dlp 回退下载（带浏览器 cookie）。可被测试替换。"""
        cmd = [
            "yt-dlp", "-f", "bestaudio/best", "--extract-audio",
            "--audio-format", "mp3", "--no-warnings",
            "-o", os.path.join(output_dir, "yt_audio.%(ext)s"),
        ]
        if self._cookie_file and os.path.exists(self._cookie_file):
            cmd.extend(["--cookies", self._cookie_file])
        elif self._cookie_from_browser:
            cmd.extend(["--cookies-from-browser", self._cookie_from_browser])
        cmd.append(url)
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode != 0:
            stderr = result.stderr[:500]
            hint = (
                "；Windows 若报 DPAPI/Chrome cookie 错误，请关闭浏览器重试，"
                "或用插件导出 cookies.txt 并配置 YTDLP_COOKIES_FILE"
                if "cookie" in stderr.lower() or "DPAPI" in stderr else ""
            )
            raise DouyinResolveError(f"yt-dlp 下载失败: {stderr}{hint}")
        for name in os.listdir(output_dir):
            if name.startswith("yt_audio") and name.endswith(".mp3"):
                return os.path.join(output_dir, name), "抖音视频"
        raise DouyinResolveError("yt-dlp 下载完成但未找到音频文件")

    def fetch_audio(self, url: str, output_dir: str) -> dict:
        """行为4：解析链接 → 主路直采；被风控则自动回退 yt-dlp。

        返回 {"audio_path": 音频文件路径, "title": 标题, "video_id": ID}。
        """
        video_id = self.resolve_video_id(url)
        canonical_url = f"https://www.douyin.com/video/{video_id}"
        errors = []
        # 任务临时目录首次使用时可能不存在，先创建（否则写视频文件报 No such file）
        os.makedirs(output_dir, exist_ok=True)

        # 主路：无头浏览器拦截 aweme/detail API（JS 自动签名，最稳）
        try:
            logger.info("[douyin] video_id=%s 尝试浏览器拦截主路", video_id)
            info = self._fetch_detail_via_browser(canonical_url)
            logger.info("[douyin] video_id=%s 浏览器主路成功: %s", video_id, info["title"][:50])
            video_path = os.path.join(output_dir, f"{video_id}.mp4")
            self._download_video(info["play_url"], video_path)
            logger.info("[douyin] video_id=%s 视频下载完成", video_id)
            audio_path = self._extract_audio(video_path, output_dir)
            return {
                "audio_path": audio_path, "title": info["title"],
                "video_id": video_id, "duration_ms": info.get("duration", 0),
            }
        except Exception as exc:
            errors.append(f"浏览器主路: {exc}")
            logger.warning("[douyin] video_id=%s 浏览器主路失败: %s", video_id, exc)

        # 次路：yt-dlp（带 cookie）
        try:
            logger.info("[douyin] video_id=%s 回退 yt-dlp", video_id)
            audio_path, title = self._download_with_ytdlp(canonical_url, output_dir)
            logger.info("[douyin] video_id=%s yt-dlp 成功", video_id)
            return {"audio_path": audio_path, "title": title, "video_id": video_id}
        except DouyinResolveError as ytdlp_error:
            errors.append(f"yt-dlp: {ytdlp_error}")
            logger.error("[douyin] video_id=%s yt-dlp 失败: %s", video_id, ytdlp_error)

        raise DouyinResolveError("抖音视频下载失败（" + "；".join(errors) + "）")


_douyin_service_instance = None


def get_douyin_service() -> DouyinService:
    global _douyin_service_instance
    if _douyin_service_instance is None:
        _douyin_service_instance = DouyinService()
    return _douyin_service_instance
