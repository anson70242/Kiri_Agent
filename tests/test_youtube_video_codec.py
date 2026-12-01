"""Which of the formats YouTube offers for a replay the downloader takes.

The format lists are made up in the shape YouTube's were seen to have on 2026-12-01 (14
replays read from the server): video-only formats in H.264 (`avc1`), VP9 and AV1 at each
height, the AV1 ones in mp4 like the H.264 ones, a VP9 one in mp4 over HLS, and audio-only
formats in AAC (m4a) and Opus (webm). yt-dlp's own format selection picks from them, so
the tests hold whatever way the downloader spells its wish.
"""

from __future__ import annotations

import logging
from pathlib import Path

import yt_dlp

from backend.downloader.base import DownloadSettings, VideoInfo
from backend.downloader.youtube import YoutubeDownloader


def video(format_id: str, codec: str, height: int, *, ext: str = "mp4", protocol: str = "https",
          fps: int = 60, kbps: int = 2000) -> dict:
    return {"format_id": format_id, "vcodec": codec, "acodec": "none", "height": height,
            "width": height * 16 // 9, "fps": fps, "ext": ext, "protocol": protocol, "tbr": kbps,
            "url": f"https://example.invalid/{format_id}"}


def audio(format_id: str, codec: str, ext: str, kbps: int) -> dict:
    return {"format_id": format_id, "vcodec": "none", "acodec": codec, "ext": ext, "protocol": "https",
            "tbr": kbps, "url": f"https://example.invalid/{format_id}"}


AUDIO = [audio("140", "mp4a.40.2", "m4a", 129), audio("251", "opus", "webm", 135)]
H264_720 = video("298", "avc1.4d4020", 720, kbps=2500)
H264_1080 = video("299", "avc1.64002a", 1080, kbps=4000)
VP9_1080 = video("303", "vp9", 1080, ext="webm", kbps=2500)
VP9_1080_HLS = video("617", "vp09.00.41.08", 1080, protocol="m3u8_native", kbps=5600)
AV1_720 = video("398", "av01.0.08M.08", 720, kbps=1200)
AV1_1080 = video("399", "av01.0.09M.08", 1080, kbps=2000)


def taken(offered: list[dict], max_height: int | None = 1080) -> list[str]:
    """The ids of the formats yt-dlp downloads for a replay that offers `offered`."""
    wish = YoutubeDownloader(DownloadSettings(max_height=max_height)).video_format()
    with yt_dlp.YoutubeDL({"quiet": True, "simulate": True, "format": wish}) as ydl:
        result = ydl.process_ie_result(
            {"id": "replay", "title": "replay", "formats": offered, "extractor": "youtube",
             "extractor_key": "Youtube", "webpage_url": "https://example.invalid/replay"},
            download=False)
    return [f["format_id"] for f in result["requested_formats"]]


def test_a_replay_offered_in_h264_is_taken_in_h264():
    offered = [*AUDIO, H264_720, H264_1080, VP9_1080, VP9_1080_HLS, AV1_720, AV1_1080]
    assert taken(offered) == ["299", "140"]


def test_h264_at_a_lower_height_is_taken_before_another_codec_at_a_higher_one():
    offered = [*AUDIO, H264_720, VP9_1080, VP9_1080_HLS, AV1_720, AV1_1080]
    assert taken(offered) == ["298", "140"]


def test_a_replay_without_h264_is_taken_as_before():
    offered = [*AUDIO, VP9_1080, VP9_1080_HLS, AV1_720, AV1_1080]
    assert taken(offered) == ["399", "140"]


def test_h264_above_the_height_limit_is_not_taken():
    offered = [*AUDIO, H264_720, H264_1080, AV1_720, AV1_1080]
    assert taken(offered, max_height=720) == ["298", "140"]


class FakeYtdlp:
    """Stands in for yt_dlp.YoutubeDL at a video download: writes the video and answers as
    yt-dlp does.

    Modeled: the result's `vcodec` is the codec of the video format that was taken, also
    when a video-only and an audio-only format were joined (read from yt-dlp 2026.11.04's
    result for such a pair, 2026-12-01).
    Not modeled: a failed download, the cookie retry, a result without `vcodec` (not seen).
    """

    codec = ""

    def __init__(self, opts: dict):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url: str, download: bool = True) -> dict:
        Path(self.opts["outtmpl"].replace(".%(ext)s", ".mp4").replace("%%", "%")).write_bytes(b"video")
        return {"id": "v1", "vcodec": self.codec}

    def sanitize_info(self, raw: dict) -> dict:
        return raw


def warnings_of_a_download(tmp_path, monkeypatch, caplog, codec: str) -> list[str]:
    """What the log warns of when the video of a replay comes down in `codec`."""
    monkeypatch.setattr(FakeYtdlp, "codec", codec)
    monkeypatch.setattr("yt_dlp.YoutubeDL", FakeYtdlp)
    info = VideoInfo("youtube", "v1", "https://example.invalid/v1", "今日はのんびり雑談するよ〜", "@a", "森野鈴", "20261110")
    with caplog.at_level(logging.WARNING):
        YoutubeDownloader(DownloadSettings()).download_video(info, tmp_path)
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


def test_a_video_that_came_down_in_another_codec_is_warned_of(tmp_path, monkeypatch, caplog):
    [warning] = warnings_of_a_download(tmp_path, monkeypatch, caplog, "av01.0.09M.08")
    assert "not H.264" in warning and "av01" in warning and "今日はのんびり雑談するよ〜" in warning


def test_a_video_that_came_down_in_h264_is_not_warned_of(tmp_path, monkeypatch, caplog):
    assert warnings_of_a_download(tmp_path, monkeypatch, caplog, "avc1.64002a") == []
