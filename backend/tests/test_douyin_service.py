# -*- coding: utf-8 -*-
"""抖音链接解析服务测试（TDD，行为规格）。

每个测试描述一个用户可见行为，通过公开接口验证，不依赖内部实现。
网络 / 文件系统在边界处 mock，解析逻辑用真实代码。
"""
import os

import pytest

from app.services.douyin_service import DouyinResolveError, get_douyin_service


class TestExtractUrl:
    """行为1：用户粘贴抖音 App 复制的整段分享口令，能抠出其中的链接。"""

    def test_extracts_short_link_from_full_share_text(self):
        service = get_douyin_service()
        share_text = (
            "7.43 复制打开抖音，看看【小明的作品】这是个测试视频 "
            "https://v.douyin.com/iRxyK9P/ 05/31 Ast:/ "
        )
        assert service.extract_url(share_text) == "https://v.douyin.com/iRxyK9P/"

    def test_extracts_full_video_url_from_share_text(self):
        service = get_douyin_service()
        share_text = (
            "复制链接打开抖音 https://www.douyin.com/video/7372484719365098803 "
            "看看这个内容"
        )
        assert service.extract_url(share_text) == "https://www.douyin.com/video/7372484719365098803"

    def test_pure_url_passes_through(self):
        service = get_douyin_service()
        url = "https://www.douyin.com/video/7372484719365098803"
        assert service.extract_url(url) == url

    def test_rejects_non_douyin_text(self):
        service = get_douyin_service()
        with pytest.raises(DouyinResolveError):
            service.extract_url("这只是一段没有链接的文字")


class TestResolveVideoId:
    """行为2：用户粘贴短链，系统跟随重定向拿到抖音视频 ID。"""

    def test_resolves_short_link_to_video_id(self, monkeypatch):
        # 网络边界 mock：短链 302 到含 /video/<id> 的长链
        service = get_douyin_service()
        redirects = [
            ("location", "https://www.iesdouyin.com/share/video/7372484719365098803/?region=CN"),
        ]
        monkeypatch.setattr(service, "_fetch_redirects", lambda url: redirects)
        assert service.resolve_video_id("https://v.douyin.com/iRxyK9P/") == "7372484719365098803"

    def test_extracts_video_id_from_full_url_without_network(self):
        service = get_douyin_service()
        assert service.resolve_video_id(
            "https://www.douyin.com/video/7372484719365098803"
        ) == "7372484719365098803"

    def test_raises_when_no_video_id_found(self, monkeypatch):
        service = get_douyin_service()
        monkeypatch.setattr(service, "_fetch_redirects", lambda url: [])
        with pytest.raises(DouyinResolveError):
            service.resolve_video_id("https://v.douyin.com/broken/")


class TestParseAwemeDetail:
    """行为3b：从浏览器拦截的 aweme/detail JSON 提取标题和无水印播放地址。"""

    DETAIL_JSON = {
        "aweme_detail": {
            "desc": "匿名模型 HungerG 实测 #Qoder",
            "duration": 391535,
            "video": {
                "play_addr": {
                    "url_list": [
                        "https://cdn.douyinvod.com/playwm/abc.mp4",
                        "https://cdn.douyinvod.com/play/abc.mp4",
                    ]
                }
            },
        }
    }

    def test_extracts_title_duration_and_play_url(self):
        service = get_douyin_service()
        info = service.parse_aweme_detail(self.DETAIL_JSON)
        assert info["title"] == "匿名模型 HungerG 实测 #Qoder"
        assert info["duration"] == 391535
        assert info["play_url"] == "https://cdn.douyinvod.com/play/abc.mp4"

    def test_raises_when_detail_empty(self):
        service = get_douyin_service()
        with pytest.raises(DouyinResolveError):
            service.parse_aweme_detail({"aweme_detail": None})


SHARE_PAGE_HTML = """<html><script>
window._ROUTER_DATA = {
  "loaderData": {
    "video_(id)/page": {
      "videoInfoRes": {
        "item_list": [{
          "desc": "Redis 教程 第一节",
          "video": {
            "play_addr": {
              "url_list": [
                "https://cdn.example.com/playwm/abc123.mp4",
                "https://cdn2.example.com/play/abc123.mp4"
              ]
            }
          }
        }]
      }
    }
  }
};
</script></html>"""


class TestParseSharePage:
    """行为3：从分享页 _ROUTER_DATA 提取标题和无水印播放地址。"""

    def test_extracts_title_and_watermark_free_play_url(self):
        service = get_douyin_service()
        info = service.parse_share_page(SHARE_PAGE_HTML)
        assert info["title"] == "Redis 教程 第一节"
        assert info["play_url"] == "https://cdn.example.com/play/abc123.mp4"

    def test_raises_when_router_data_missing(self):
        service = get_douyin_service()
        with pytest.raises(DouyinResolveError):
            service.parse_share_page("<html><body>蜘蛛壳</body></html>")


class TestFetchAudioFallback:
    """行为4：主路（浏览器拦截）失败时，自动回退 yt-dlp 下载音频。"""

    def test_falls_back_to_ytdlp_when_browser_fails(self, monkeypatch, tmp_path):
        service = get_douyin_service()
        # 网络边界 mock：浏览器主路失败
        def fail_browser(url):
            raise DouyinResolveError("浏览器未获取到视频详情")

        monkeypatch.setattr(service, "_fetch_detail_via_browser", fail_browser)
        audio_file = tmp_path / "video.mp3"
        audio_file.write_bytes(b"fake audio")
        calls = []

        def fake_ytdlp(url, output_dir):
            calls.append(url)
            return str(audio_file), "从 yt-dlp 拿到的标题"

        monkeypatch.setattr(service, "_download_with_ytdlp", fake_ytdlp)

        result = service.fetch_audio("https://www.douyin.com/video/7372484719365098803", str(tmp_path))

        assert result["audio_path"] == str(audio_file)
        assert result["title"] == "从 yt-dlp 拿到的标题"
        assert calls == ["https://www.douyin.com/video/7372484719365098803"]

    def test_creates_output_dir_if_missing(self, monkeypatch, tmp_path):
        """行为4b：临时目录不存在时自动创建（真实任务目录首次使用时不存在）。"""
        service = get_douyin_service()
        nested = tmp_path / "not-yet-created" / "task-id"
        monkeypatch.setattr(
            service, "_fetch_detail_via_browser",
            lambda url: {"title": "标题", "duration": 100, "play_url": "https://cdn/play.mp4"},
        )
        monkeypatch.setattr(service, "_download_video", lambda url, path: path)

        def fake_extract(video_path, out_dir):
            # _extract_audio 也会写文件到 out_dir，模拟它确认目录存在
            assert os.path.isdir(out_dir)
            return os.path.join(out_dir, "audio.wav")

        monkeypatch.setattr(service, "_extract_audio", fake_extract)

        result = service.fetch_audio("https://www.douyin.com/video/123", str(nested))
        assert os.path.isdir(str(nested))
        assert result["title"] == "标题"

    def test_uses_browser_detail_when_available(self, monkeypatch, tmp_path):
        service = get_douyin_service()
        monkeypatch.setattr(
            service, "_fetch_detail_via_browser",
            lambda url: {"title": "Redis 教程 第一节", "duration": 100, "play_url": "https://cdn/play.mp4"},
        )
        monkeypatch.setattr(service, "_download_with_ytdlp", lambda url, out: pytest.fail("不应回退"))
        monkeypatch.setattr(service, "_download_video", lambda url, path: path)
        monkeypatch.setattr(service, "_extract_audio", lambda video_path, out_dir: str(tmp_path / "audio.wav"))

        result = service.fetch_audio("https://www.douyin.com/video/7372484719365098803", str(tmp_path))
        assert result["title"] == "Redis 教程 第一节"
