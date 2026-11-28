"""Archive (录播): one stream's folder on disk and the artifacts in it.

This module owns the on-disk layout; other code asks it instead of spelling an artifact
suffix or counting folder levels:

    <downloads root>/<creator>/<YYYYMMDD>/<title>/<stem><suffix>

where the stem is `[YYYYMMDD][creator] title` made safe for file names.

Lookup rule: an artifact is the file named video stem + its suffix; when that file is absent,
the first file in sorted name order with that suffix. The video of an archive opened from a
folder is its largest `.mp4`.

An `Archive` is a snapshot of its folder taken when it is opened; open it again to see
files written since. `Downloads` is the downloads root: listing every archive, and opening
one by the folder reference a client sends.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# platform -> the suffix of the raw chat downloaded from it
RAW_CHAT_SUFFIX = {"youtube": ".live_chat.json", "twitch": ".chat.json", "twitcasting": ".comments.json"}


class Artifact(Enum):
    """One kind of file of an archive, by its file name suffix(es)."""

    VIDEO = (".mp4",)
    RAW_CHAT = tuple(RAW_CHAT_SUFFIX.values())  # as downloaded, one suffix per platform
    CHAT = (".chat_parsed.json",)  # cleaned chat
    TRANSCRIPT = (".transcript.json",)  # Japanese subtitles (backend.asr)
    CHINESE_TRANSCRIPT = (".zh.transcript.json",)  # Chinese subtitles (backend.translate)
    HIGHLIGHTS = (".highlights.json",)  # 路灯表 (backend.analysis)
    DRIVE_LINK = (".drive_link.json",)  # where editors download the drive copy (a DriveLink)
    FLASH_LINK = (".flash_link.json",)  # where editors download the flash transfer (a FlashLink)

    @property
    def suffixes(self) -> tuple[str, ...]:
        return self.value

    def matches(self, name: str) -> bool:
        """Whether a file name carries this artifact's suffix. The transcript's suffix is
        also the end of the Chinese transcript's; those never count as the transcript."""
        if self is Artifact.TRANSCRIPT and Artifact.CHINESE_TRANSCRIPT.matches(name):
            return False
        return name.endswith(self.suffixes)

    def stem_of(self, name: str) -> str:
        """`name` without this artifact's suffix (the stem it was named after)."""
        for suffix in self.suffixes:
            if name.endswith(suffix):
                return name.removesuffix(suffix)
        return name

    @staticmethod
    def transcript(lang: str) -> Artifact:
        """The transcript in `lang`: "zh" is the Chinese transcript, anything else Japanese."""
        return Artifact.CHINESE_TRANSCRIPT if lang == "zh" else Artifact.TRANSCRIPT


@dataclass(frozen=True)
class DriveLink:
    """An archive's drive link: the address editors download its drive copy from."""

    url: str  # the address, extraction code inside (`https://pan.quark.cn/s/…?pwd=…`)
    code: str  # the extraction code
    path: str  # the zip's path on the drive: `录播/某主播/[20261118][某主播] 标题.zip`
    made: datetime  # when the link was made

    def to_dict(self) -> dict[str, str]:
        """As saved, and as the archives API returns it (`made` in ISO 8601)."""
        return {"url": self.url, "code": self.code, "path": self.path, "made": self.made.isoformat()}

    @classmethod
    def from_dict(cls, data: Any) -> DriveLink:
        """Raises ValueError for anything `to_dict` does not make."""
        if not isinstance(data, dict):
            raise ValueError(f"expected an object, got {type(data).__name__}")
        fields = {k: data.get(k) for k in ("url", "code", "path", "made")}
        if not all(isinstance(v, str) and v for v in fields.values()):
            raise ValueError("url, code, path and made must be non-empty strings")
        return cls(fields["url"], fields["code"], fields["path"], datetime.fromisoformat(fields["made"]))


@dataclass(frozen=True)
class FlashLink:
    """An archive's flash link: the address editors download its flash transfer from, until
    it expires. Both times carry a time zone."""

    url: str = field(repr=False)  # the address, left out of the object's text so that logging one never logs it
    expires: datetime  # when the link stops working
    made: datetime  # when the flash transfer was started

    def expired(self, now: datetime) -> bool:
        return now >= self.expires

    def to_dict(self) -> dict[str, str]:
        """As saved, and as the archives API returns it (times in ISO 8601)."""
        return {"url": self.url, "expires": self.expires.isoformat(), "made": self.made.isoformat()}

    @classmethod
    def from_dict(cls, data: Any) -> FlashLink:
        """Raises ValueError for anything `to_dict` does not make. The error's text never
        holds the address."""
        if not isinstance(data, dict):
            raise ValueError(f"expected an object, got {type(data).__name__}")
        fields = {k: data.get(k) for k in ("url", "expires", "made")}
        if not all(isinstance(v, str) and v for v in fields.values()):
            raise ValueError("url, expires and made must be non-empty strings")
        expires, made = datetime.fromisoformat(fields["expires"]), datetime.fromisoformat(fields["made"])
        if expires.tzinfo is None or made.tzinfo is None:
            raise ValueError("expires and made must carry a time zone")
        return cls(fields["url"], expires, made)


DOWNLOADING_SUFFIX = ".part"  # a download in progress (the video, or Twitch raw chat being fetched)
SAVING_SUFFIX = ".tmp"  # an artifact being saved by a stage: never a download in progress
DRIVE_COPIES_FOLDER = ".drive_copies"  # under the downloads root: drive copy zips being uploaded
GROUP_FILES_FOLDER = ".group_files"  # under the downloads root: group files between QQ and the drive
FLASH_STAGING_FOLDER = ".flash_staging"  # under the downloads root: files made for flash transfers


@dataclass(frozen=True)
class _Entry:
    name: str
    size: int
    mtime: float
    mtime_ns: int


@dataclass(frozen=True)
class _Snapshot:
    entries: tuple[_Entry, ...]  # the plain files directly in the folder, sorted by name
    folder_mtime: float


def _scan(folder: Path) -> _Snapshot:
    """Raises OSError when the folder is gone (e.g. deleted while being listed). A file that
    goes while the folder is scanned (a `.part` or `.tmp` renamed to its final name) is
    left out; the rest of the folder still counts."""
    folder_mtime = folder.stat().st_mtime
    entries = []
    with os.scandir(folder) as it:
        for e in it:
            try:
                if e.is_file():
                    st = e.stat()
                    entries.append(_Entry(e.name, st.st_size, st.st_mtime, st.st_mtime_ns))
            except FileNotFoundError:
                continue
    return _Snapshot(tuple(sorted(entries, key=lambda e: e.name)), folder_mtime)


def _scan_if_there(folder: Path) -> _Snapshot:
    """`_scan`, but a folder that does not exist yet is empty."""
    try:
        return _scan(folder)
    except FileNotFoundError:
        return _Snapshot((), 0.0)


def _largest_video(entries: tuple[_Entry, ...]) -> _Entry | None:
    """The finished video: the largest `.mp4` (yt-dlp may leave format fragments around)."""
    mp4s = [e for e in entries if Artifact.VIDEO.matches(e.name)]
    return max(mp4s, key=lambda e: e.size) if mp4s else None


DATE_RE = re.compile(r"\d{8}")  # YYYYMMDD
DATED_NAME_RE = re.compile(r"\[(\d{8})\]")  # a file name's `[YYYYMMDD]` prefix


def file_date(path: Path) -> str:
    """The `YYYYMMDD` of one artifact file: its archive's date folder, else the `[YYYYMMDD]`
    prefix of the file's own name (never another file's); "" when neither says."""
    date_folder = path.parent.parent.name
    if DATE_RE.fullmatch(date_folder):
        return date_folder
    m = DATED_NAME_RE.match(path.name)
    return m.group(1) if m else ""


class Archive:
    """One archive folder. Open it with `from_folder` or `from_video`, or through `Downloads`."""

    def __init__(self, folder: Path, stem: str | None, snapshot: _Snapshot, root: Path | None) -> None:
        self.folder = folder
        self.stem = stem  # what the artifacts are named after (the video's name less its extension); None without a video
        self.root = root  # the downloads root, when known
        self._entries = snapshot.entries
        self._folder_mtime = snapshot.folder_mtime

    @classmethod
    def from_folder(cls, folder: Path, root: Path | None = None) -> Archive:
        """The archive in `folder`; its video is the largest `.mp4` in it. Raises OSError
        when the folder cannot be read."""
        snapshot = _scan(folder)
        video = _largest_video(snapshot.entries)
        return cls(folder, Artifact.VIDEO.stem_of(video.name) if video else None, snapshot, root)

    @classmethod
    def from_video(cls, video: Path) -> Archive:
        """The archive `video` belongs to (neither need exist yet); artifacts are named after
        it without its extension, whatever the format (`x.mkv` -> `x.transcript.json`)."""
        return cls(video.parent, video.stem, _scan_if_there(video.parent), None)

    # ---- where it is ----

    @property
    def ref(self) -> str:
        """The folder reference (`creator/date/title`, relative to the downloads root): the
        `folder` value in dashboard URLs."""
        if self.root is None:
            raise ValueError(f"no downloads root known for {self.folder}")
        return self.folder.relative_to(self.root).as_posix()

    @property
    def creator(self) -> str:
        """The streamer the archive is filed under: the top folder below the downloads root."""
        if self.root is not None:
            return self.folder.relative_to(self.root).parts[0]
        return self.folder.parent.parent.name

    @property
    def date_folder(self) -> str:
        """The name of the date folder, as on disk (`YYYYMMDD` for every archive the downloader made)."""
        return self.folder.parent.name

    @property
    def title(self) -> str:
        return self.folder.name

    @property
    def size(self) -> int:
        """Total bytes of the files in the folder."""
        return sum(e.size for e in self._entries)

    @property
    def mtime(self) -> float:
        """When a file in it last changed (the folder's own time when it is empty)."""
        return max((e.mtime for e in self._entries), default=self._folder_mtime)

    def member(self, name: str) -> Path | None:
        """The plain file `name` directly inside the archive, or None when there is none.
        Raises ValueError for a name that is not a bare file name inside the folder."""
        base = self.folder.resolve()
        path = (base / name).resolve()
        if not name or Path(name).name != name or path.parent != base:
            raise ValueError(f"bad file name: {name!r}")
        return path if path.is_file() else None

    # ---- what it has ----

    def files(self, artifact: Artifact) -> list[Path]:
        """Every file in the archive with this artifact's suffix, in sorted name order."""
        return [self.folder / e.name for e in self._entries if artifact.matches(e.name)]

    def file(self, artifact: Artifact) -> Path | None:
        """The artifact's file (see the lookup rule), or None when the archive lacks it."""
        names = {e.name for e in self._entries}
        if self.stem is not None:
            for suffix in artifact.suffixes:
                if self.stem + suffix in names:
                    return self.folder / (self.stem + suffix)
        if artifact is Artifact.VIDEO:
            video = _largest_video(self._entries)
            return self.folder / video.name if video else None
        found = self.files(artifact)
        return found[0] if found else None

    def _entry(self, artifact: Artifact) -> _Entry | None:
        file = self.file(artifact)
        return next((e for e in self._entries if e.name == file.name), None) if file else None

    @property
    def video(self) -> Path | None:
        return self.file(Artifact.VIDEO)

    @property
    def video_size(self) -> int:
        """Bytes of the video; 0 without one."""
        entry = self._entry(Artifact.VIDEO)
        return entry.size if entry else 0

    def require(self, artifact: Artifact) -> Path:
        """The artifact's file; raises ArtifactMissing when the archive lacks it."""
        path = self.file(artifact)
        if path is None:
            raise ArtifactMissing(artifact, self.folder)
        return path

    def has(self, artifact: Artifact) -> bool:
        return self.file(artifact) is not None

    def present(self) -> set[Artifact]:
        """The artifacts this archive has."""
        return {a for a in Artifact if self.has(a)}

    @property
    def downloading(self) -> bool:
        """No video yet, or a download in progress (a `.part` file) in the folder."""
        return self.video is None or any(Path(e.name).suffix == DOWNLOADING_SUFFIX for e in self._entries)

    # ---- reading ----

    def read(self, artifact: Artifact) -> Any:
        """The artifact's JSON contents, parsed. Raises ArtifactMissing when the archive
        lacks it, ArtifactDamaged when it is not readable JSON."""
        return read_file(self.require(artifact), artifact)

    def read_chat(self) -> list[dict]:
        """The cleaned chat's messages (none when the file holds something other than a list)."""
        data = self.read(Artifact.CHAT)
        return data if isinstance(data, list) else []

    def read_transcript(self, lang: str = "ja") -> Any:
        """The transcript's segments: Japanese, or with `lang` "zh" the Chinese transcript."""
        return self.read(Artifact.transcript(lang))

    def read_highlights(self) -> dict[str, Any]:
        """The highlight table (路灯表) as stored: an object, with its segments under "rows"."""
        return self.read(Artifact.HIGHLIGHTS)

    def highlight_rows(self) -> list[dict]:
        """The highlight table's rows, one per segment (none when it lists none)."""
        return self.read_highlights().get("rows") or []

    def subject(self) -> str:
        """The live's subject (直播主题) from the highlight table, trimmed; empty (none) when the
        archive has no highlight table, when it cannot be read or is not an object, or when its
        subject is missing, empty or not a text. Never raises for any of these."""
        try:
            subject = self.read_highlights().get("subject")
        except (ArtifactMissing, ArtifactDamaged, OSError):
            return ""
        return subject.strip() if isinstance(subject, str) else ""

    def read_drive_link(self) -> DriveLink:
        """The drive link. Raises ArtifactMissing when the archive has none, ArtifactDamaged
        when its file is not one `save` wrote."""
        path = self.require(Artifact.DRIVE_LINK)
        data = read_file(path, Artifact.DRIVE_LINK)
        try:
            return DriveLink.from_dict(data)
        except ValueError as e:
            raise ArtifactDamaged(Artifact.DRIVE_LINK, path, str(e)) from None

    def read_flash_link(self) -> FlashLink:
        """The flash link, expired or not. Raises ArtifactMissing when the archive has none,
        ArtifactDamaged when its file is not one `save` wrote."""
        path = self.require(Artifact.FLASH_LINK)
        data = read_file(path, Artifact.FLASH_LINK)
        try:
            return FlashLink.from_dict(data)
        except ValueError as e:
            raise ArtifactDamaged(Artifact.FLASH_LINK, path, str(e)) from None

    def chat_count(self) -> int:
        """How many chat messages the archive has; 0 when it has no readable chat. Cached
        until the chat file changes."""
        entry = self._entry(Artifact.CHAT)
        if entry is None:
            return 0
        path = self.folder / entry.name
        cached = _chat_counts.get(path)
        if cached and cached[0] == entry.mtime_ns:
            return cached[1]
        try:
            n = len(self.read_chat())
        except (ArtifactMissing, ArtifactDamaged, OSError):
            n = 0
        _chat_counts[path] = (entry.mtime_ns, n)
        return n

    # ---- saving ----

    @classmethod
    def from_file(cls, path: Path) -> Archive:
        """The archive an artifact file (e.g. a raw chat) belongs to, its artifacts named after
        that file's stem. Raises ValueError when the name carries no artifact suffix."""
        artifact = next((a for a in Artifact if a.matches(path.name)), None)
        if artifact is None:
            raise ValueError(f"not an artifact file: {path.name}")
        return cls(path.parent, artifact.stem_of(path.name), _scan_if_there(path.parent), None)

    def save(self, artifact: Artifact, content: Any) -> Path:
        """Write the artifact's content atomically (through `<name>.tmp`, then a rename) to the
        file named after the archive's stem (see `artifact_name`) and return that file. The
        archive sees the new file afterwards."""
        if artifact in (Artifact.VIDEO, Artifact.RAW_CHAT):
            raise ValueError(f"the {artifact.name.lower()} is downloaded, not saved through the archive")
        if self.stem is None:
            raise ValueError(f"no video stem to name a {artifact.name.lower()} after in {self.folder}")
        out = self.folder / artifact_name(self.stem, artifact)
        tmp = out.with_name(out.name + SAVING_SUFFIX)
        tmp.write_text(self._serialize(artifact, content), encoding="utf-8")
        tmp.replace(out)
        snapshot = _scan(self.folder)
        self._entries, self._folder_mtime = snapshot.entries, snapshot.folder_mtime
        return out

    @staticmethod
    def _serialize(artifact: Artifact, content: Any) -> str:
        """An artifact's bytes on disk: the highlight table, the drive link (a DriveLink) and
        the flash link (a FlashLink) indented by one space; the lists (chat, transcripts) one
        compact item per line."""
        for link_artifact, link_type in ((Artifact.DRIVE_LINK, DriveLink), (Artifact.FLASH_LINK, FlashLink)):
            if artifact is link_artifact:
                if not isinstance(content, link_type):
                    raise TypeError(f"a {artifact.name.lower().replace('_', ' ')} is saved as a "
                                    f"{link_type.__name__}, got {type(content).__name__}")
                return json.dumps(content.to_dict(), ensure_ascii=False, indent=1)
        if artifact is Artifact.HIGHLIGHTS:
            return json.dumps(content, ensure_ascii=False, indent=1)
        body = ",\n".join("  " + json.dumps(x, ensure_ascii=False) for x in content)
        return f"[\n{body}\n]\n" if content else "[]\n"


def read_file(path: Path, artifact: Artifact) -> Any:
    """The JSON contents of `path`, read as `artifact` (a file a person points at, which
    need not sit in an archive). Raises ArtifactMissing when it is gone, ArtifactDamaged
    when it is not readable JSON, or is a highlight table that is not an object."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ArtifactMissing(artifact, path) from None
    except ValueError as e:  # bad JSON, or not UTF-8
        raise ArtifactDamaged(artifact, path, str(e)) from None
    if artifact is Artifact.HIGHLIGHTS and not isinstance(data, dict):
        raise ArtifactDamaged(artifact, path, f"expected an object, got {type(data).__name__}")
    return data


# chat file -> (mtime_ns, message count): listing every archive must not re-read every chat
_chat_counts: dict[Path, tuple[int, int]] = {}


class Downloads:
    """The downloads root: every archive under it, and client-supplied folder references."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    @property
    def drive_copies(self) -> Path:
        """Where drive copy zips are built while they are uploaded: on the downloads volume,
        outside every archive. Never a creator folder (`safe_name` strips a leading dot), and
        never listed as an archive."""
        return self.root / DRIVE_COPIES_FOLDER

    @property
    def group_files(self) -> Path:
        """Where group files wait between QQ and the drive (backend.group_files): beside the
        drive copies, outside every archive, never listed as an archive."""
        return self.root / GROUP_FILES_FOLDER

    @property
    def flash_staging(self) -> Path:
        """Where the files a flash transfer needs and no archive holds (subtitles, the
        highlight table's sheet, the parts of a cut video) wait until it is uploaded: on the
        downloads volume, which the flash service sees, outside every archive, never listed
        as an archive. One folder per archive below it, at the archive's folder reference."""
        return self.root / FLASH_STAGING_FOLDER

    def flash_staging_of(self, folder: Path) -> Path:
        """The staging folder of the archive in `folder` (under `flash_staging`, at its folder
        reference). Raises ValueError for a folder outside the root."""
        return self.flash_staging / self.ref(folder)

    def remove_flash_staging(self, folder: Path) -> None:
        """Remove the staging folder of the archive in `folder`, and the folders above it up
        to `flash_staging` (included) that it leaves empty; nothing happens when there is
        none, or for a folder outside the root."""
        try:
            staging = self.flash_staging_of(folder)
        except ValueError:
            return
        if not staging.exists():
            return
        shutil.rmtree(staging, ignore_errors=True)
        for parent in staging.parents:
            if not parent.is_relative_to(self.flash_staging):
                break
            try:
                parent.rmdir()
            except OSError:  # not empty, or already gone
                break

    def remove_flash_staging_but(self, keep: Iterable[Path] = ()) -> int:
        """Remove every staging folder but those of the archive folders in `keep` (outside
        the root: ignored), and the folders left empty; returns how many were kept."""
        place = self.flash_staging
        if not place.exists():
            return 0
        kept: set[Path] = set()
        for folder in keep:
            try:
                kept.add(self.flash_staging_of(folder))
            except ValueError:
                continue
        if kept:
            _remove_all_but(place, kept)
        else:
            shutil.rmtree(place, ignore_errors=True)
        return len(kept)

    def list(self) -> list[Archive]:
        """Every `<creator>/<date>/<title>/` archive, newest first by date, then by when a file
        in it last changed. Folders that vanish while being listed are skipped, and
        dot-folders (such as FLASH_STAGING_FOLDER) are not looked into."""
        if not self.root.is_dir():
            return []
        archives = []
        for folder in self.root.glob("*/*/*"):
            if any(part.startswith(".") for part in folder.relative_to(self.root).parts):
                continue
            if folder.is_dir():
                try:
                    archives.append(Archive.from_folder(folder, self.root))
                except OSError:
                    continue  # vanished mid-scan (e.g. yt-dlp renaming, or pruned)
        archives.sort(key=lambda a: (a.date_folder, a.mtime), reverse=True)
        return archives

    def open(self, ref: str) -> Archive:
        """The archive a client-supplied folder reference names. Raises ArchiveNotFound for
        anything outside the root, the root itself, or what is not a folder."""
        path = (self.root / ref).resolve()
        if path == self.root or not path.is_relative_to(self.root) or not path.is_dir():
            raise ArchiveNotFound(ref)
        try:
            return Archive.from_folder(path, self.root)
        except FileNotFoundError:
            raise ArchiveNotFound(ref) from None

    def ref(self, folder: Path) -> str:
        """The folder reference of an archive folder under the root: the `folder` value in
        dashboard URLs, which `open` turns back into the archive. Raises ValueError for a
        folder outside the root."""
        return folder.resolve().relative_to(self.root).as_posix()

    def prune(self, protect: Path, keep: int, processing: Iterable[Path] = ()) -> list[Path]:
        """Delete the oldest archives of `protect`'s creator beyond `keep`, oldest first by date,
        then by the archive folder's modification time; never `protect` itself (the one just
        downloaded), nor an archive folder in `processing` (still being processed). Such an
        archive is spared, not deleted in place of a newer one: the creator keeps more than
        `keep` for a while, and a later prune catches up. A date folder left empty goes too.
        Does nothing unless the creator folder is directly under the downloads root. Returns
        the archive folders deleted."""
        creator = protect.parent.parent
        if creator.resolve().parent != self.root:  # never delete outside the downloads root
            log.error("not pruning %s: not directly under %s", creator, self.root)
            return []
        busy = {p.resolve() for p in processing}
        folders = [t for d in creator.iterdir() if d.is_dir() for t in d.iterdir() if t.is_dir()]
        folders.sort(key=lambda p: (p.parent.name, p.stat().st_mtime))
        excess = len(folders) - keep
        removed: list[Path] = []
        for folder in folders:
            if excess <= 0:
                break
            if folder == protect:
                continue
            if folder.resolve() in busy:
                excess -= 1
                continue
            shutil.rmtree(folder)
            removed.append(folder)
            excess -= 1
            log.info("pruned old archive: %s", folder)
            if not any(folder.parent.iterdir()):
                folder.parent.rmdir()
        return removed


def _remove_all_but(folder: Path, kept: set[Path]) -> None:
    """Remove everything in `folder` but the folders `kept` and the folders that lead to
    them; a folder left empty goes too."""
    for entry in list(folder.iterdir()):
        if entry in kept:
            continue
        if entry.is_dir() and any(k.is_relative_to(entry) for k in kept):
            _remove_all_but(entry, kept)
            if not any(entry.iterdir()):
                entry.rmdir()
        elif entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink(missing_ok=True)


def archive_folders_under(path: Path) -> list[Path]:
    """`path` when it is an archive folder (it holds an artifact), else the archive folders
    below it, at any depth, in name order: a folder a person points at, which need not be
    the downloads root. Dot-folders (such as DRIVE_COPIES_FOLDER) are not looked into."""
    try:
        if Archive.from_folder(path).present():
            return [path]
        subfolders = sorted(p for p in path.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return []
    return [a for p in subfolders for a in archive_folders_under(p)]


# ---- naming a new archive ----

def safe_name(name: str, max_len: int = 150) -> str:
    """Make `name` safe as a Windows / Linux file or folder name."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = " ".join(name.split()).strip(" .")
    return name[:max_len].rstrip(" .") or "_"


def creator_folder(creator: str) -> str:
    """The name of the folder a creator's archives are filed under (the archive's `creator`):
    one folder name, whatever `creator` holds."""
    return safe_name(creator)


def name_archive(creator: str, date: str, title: str) -> tuple[Path, str]:
    """Where a stream about to be downloaded goes: its folder relative to the downloads root
    (`<creator>/<YYYYMMDD>/<title>`) and the stem its files are named after
    (`[YYYYMMDD][creator] title`), both made safe for file names."""
    return Path(creator_folder(creator), date, safe_name(title)), safe_name(f"[{date}][{creator}] {title}")


def artifact_name(stem: str, artifact: Artifact, platform: str | None = None) -> str:
    """The file name of `artifact` in an archive whose files are named after `stem`. Raw chat
    is named by the `platform` it came from; raises ValueError without a known one."""
    if artifact is Artifact.RAW_CHAT:
        if platform not in RAW_CHAT_SUFFIX:
            raise ValueError(f"a raw chat is named by its platform ({', '.join(RAW_CHAT_SUFFIX)}), "
                             f"got {platform!r}")
        return stem + RAW_CHAT_SUFFIX[platform]
    return stem + artifact.suffixes[0]


def raw_chat_platform(name: str) -> str | None:
    """The platform a raw chat file came from, by its name's suffix; None for a file name
    that is not a raw chat."""
    return next((p for p, suffix in RAW_CHAT_SUFFIX.items() if name.endswith(suffix)), None)


class ArchiveNotFound(LookupError):
    """No archive under the downloads root by that folder reference."""


class ArtifactMissing(LookupError):
    """The archive has no such artifact."""

    def __init__(self, artifact: Artifact, path: Path) -> None:
        super().__init__(f"no {artifact.name.lower()} in {path}")
        self.artifact, self.path = artifact, path


class ArtifactDamaged(ValueError):
    """The artifact's file exists but cannot be parsed."""

    def __init__(self, artifact: Artifact, path: Path, reason: str) -> None:
        super().__init__(f"{path.name}: {reason}")
        self.artifact, self.path = artifact, path
