"""YouTube: video and chat replay, both through yt-dlp.

Chat replay is yt-dlp's `live_chat` "subtitle": the raw YouTube chat actions, one JSON
object per line. YouTube only offers it for finished streams (and premieres), and
sometimes only hours after the stream ends.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from backend.archive import Artifact, artifact_name

from .base import ChatNotReady, DownloadError, PlatformDownloader, ReplayNotReady, VideoInfo, outtmpl

log = logging.getLogger(__name__)

# What YouTube answers for a live that has ended while its replay is not out yet. yt-dlp
# gives it as an error, where a read that gets further answers `post_live`; from the server
# it is what the read with cookies gets, after the "not a bot" wall stopped the one without
# (seen in the server's log, yt-dlp 2026.11.04, 2026-12-08).
LIVE_ENDED = "This live event has ended"


class YoutubeDownloader(PlatformDownloader):
    platform = "youtube"
    url_re = re.compile(r"(?:^|[/.])(?:youtube\.com|youtu\.be)/", re.I)

    def info(self, url: str) -> VideoInfo:
        try:
            return super().info(url)
        except DownloadError as e:
            if LIVE_ENDED in str(e):
                raise ReplayNotReady(str(e)) from e
            raise

    def video_format(self) -> str:
        # H.264 + AAC in mp4, up to max_height: Premiere Pro opens neither AV1 nor VP9, and
        # yt-dlp takes those first when only the container is asked for (AV1 comes in mp4 too).
        h = f"[height<={self.settings.max_height}]" if self.settings.max_height else ""
        return f"bv*{h}[vcodec^=avc1]+ba[ext=m4a]/bv*{h}[ext=mp4]+ba[ext=m4a]/b{h}[ext=mp4]/bv*{h}+ba/b{h}/bv*+ba/b"

    def video_downloaded(self, raw: dict[str, Any], video: Path) -> None:
        # The replay offered no H.264 (`video_format`): said in the log only.
        codec = str(raw.get("vcodec") or "")
        if codec and not codec.startswith("avc1"):
            log.warning("video is not H.264 (%s), Premiere Pro will not open it: %s", codec, video.name)

    def download_raw_chat(self, info: VideoInfo, out_dir: Path) -> Path:
        path = out_dir / artifact_name(info.stem, Artifact.RAW_CHAT, self.platform)
        if path.exists():
            return path
        try:
            self._ytdlp(info.url, {
                "skip_download": True,
                "writesubtitles": True,
                "subtitleslangs": ["live_chat"],
                "outtmpl": str(outtmpl(out_dir, info.stem)),
            })
        except DownloadError as e:
            if info.live_status == "post_live":  # still processing: worth retrying later
                raise ChatNotReady(f"stream still processing: {e}") from e
            raise
        if not path.exists():
            raise ChatNotReady("no chat replay yet (YouTube can take hours after the stream ends)")
        return path
