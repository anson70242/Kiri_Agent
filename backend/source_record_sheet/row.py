"""A row of a source record sheet: its kind, its values, and the text each cell gets.

    配信者 | 日期 | 项目类型 | 闪传链接
    森野鈴 | 2026/11/5 | 杂谈 录播 | 今日はのんびり雑談するよ〜（有效至 2026/12/23）⏎ 全部下载 (the link)
    森野鈴 | 2026/11/6 | 录播 | 歌枠リレー（有效至 2026/11/20）⏎ 闪传链接 (the link)

项目类型 is the live's subject, one space and the row's kind; the kind alone for a live
without a subject.

The link cell never shows the address: the address is behind its label. A 录播 row holds
the short download link or the flash link, whichever the live's message gave; either way it
is the live's one 录播 row (the record of rows written does not tell them apart).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum

from backend.tencent_docs import CellValue, Segment

HONG_KONG = timezone(timedelta(hours=8))  # whatever the server's clock is set to, as the archive is dated

# The sheet's headers, found by their text in its first row.
STREAMER = "配信者"
DATE = "日期"
KIND = "项目类型"
LINK = "闪传链接"
HEADERS = (STREAMER, DATE, KIND, LINK)


class RowKind(StrEnum):
    """What a row holds, as written under 项目类型."""

    ARCHIVE = "录播"  # the archive's short download link or its flash link
    DRIVE_COPY = "网盘"  # the drive copy's drive link


LABELS = {RowKind.ARCHIVE: "全部下载", RowKind.DRIVE_COPY: "网盘链接"}  # the text the link sits behind
FLASH_LABEL = "闪传链接"  # what a 录播 row's flash link sits behind, in place of 全部下载


@dataclass(frozen=True)
class SheetRow:
    """What one row says about one live."""

    kind: RowKind
    streamer: str  # the streamer's roster name
    date: str  # the archive's date, `YYYYMMDD` (its date folder)
    title: str  # the live's title
    link: str = field(repr=False)  # the short download link, the flash link or the drive link: never logged
    expires: float | None = None  # when a short download link or a flash link stops working (epoch seconds)
    stream_id: str = ""  # with the streamer, tells lives apart (the record of rows written)
    # A 录播 row's link is the flash link, not the short download link. A job saved before
    # flash links existed has no such field: it holds a short download link.
    flash: bool = False
    # The live's subject (直播主题), fixed when the row is told; empty: none. A job saved
    # before subjects existed has no such field: its row has none.
    subject: str = ""

    @property
    def label(self) -> str:
        """The text the link sits behind."""
        return FLASH_LABEL if self.flash else LABELS[self.kind]

    def cells(self) -> dict[str, CellValue]:
        """Each header's cell."""
        first_line = self.title
        if self.expires is not None:
            first_line += f"（有效至 {slashed(datetime.fromtimestamp(self.expires, HONG_KONG).strftime('%Y%m%d'))}）"
        kind_cell = f"{self.subject} {self.kind}" if self.subject else str(self.kind)
        return {STREAMER: self.streamer, DATE: slashed(self.date), KIND: kind_cell,
                LINK: [Segment(first_line + "\n"), Segment(self.label, self.link)]}


def slashed(date: str) -> str:
    """`20261105` -> `2026/11/5`, as the sheet's own dates; anything else as it is."""
    if len(date) == 8 and date.isdigit():
        return f"{int(date[:4])}/{int(date[4:6])}/{int(date[6:])}"
    return date
