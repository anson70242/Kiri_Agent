"""The pipeline tells the source record sheet the live's subject at both its tellings ("全部处理完成",
and "网盘上传完成" with a drive link): the archive's, read at that moment; an empty one for an
archive without a highlight table or without a subject in it, and it still tells. A recorder
stands in for the module. Through the automatic download with a fake clock and a fake drive."""

from __future__ import annotations

import pytest

from backend.archive import Archive, Artifact
from backend.drive import DriveCopy

from .test_drive_stage import FakeDrive, downloaded, step
from .test_source_record_pipeline import recorded

DRIVE_LINK = "https://drive.example/s/MadeUp42?pwd=q7w8"
ROWS = [{"start": "00:00:00", "end": "00:05:00", "score": 5, "top_pick": None}]


def analyzed(folder, table) -> None:
    """The archive's highlight table, as the analysis saved it."""
    Archive.from_folder(folder).save(Artifact.HIGHLIGHTS, table)


def subjects(record) -> list[tuple[str, str]]:
    return [(what, values["subject"]) for what, _, values in record.told]


def test_both_tellings_carry_the_archives_subject(tmp_path):
    ad, _, _, record = recorded(tmp_path, FakeDrive(DriveCopy("录播/A/v.zip", DRIVE_LINK)))
    folder = downloaded(ad)
    analyzed(folder, {"title": "title v1", "subject": "战地6", "rows": ROWS})
    step(ad, "transcribe")
    step(ad, "drive")

    assert subjects(record) == [("processed", "战地6"), ("uploaded", "战地6")]


def test_each_telling_reads_the_subject_at_its_own_moment(tmp_path):
    ad, _, _, record = recorded(tmp_path, FakeDrive(DriveCopy("录播/A/v.zip", DRIVE_LINK)))
    folder = downloaded(ad)
    step(ad, "transcribe")  # no highlight table yet
    analyzed(folder, {"title": "title v1", "subject": "战地6", "rows": ROWS})
    step(ad, "drive")

    assert subjects(record) == [("processed", ""), ("uploaded", "战地6")]


@pytest.mark.parametrize("table", [None, {"title": "title v1", "rows": ROWS}], ids=["no table", "no subject"])
def test_an_archive_without_a_subject_tells_an_empty_one_and_still_tells(tmp_path, table):
    ad, _, _, record = recorded(tmp_path, FakeDrive(DriveCopy("录播/A/v.zip", DRIVE_LINK)))
    folder = downloaded(ad)
    if table is not None:
        analyzed(folder, table)
    step(ad, "transcribe")
    step(ad, "drive")

    assert subjects(record) == [("processed", ""), ("uploaded", "")]
