"""An archive's subject, as the Archive module answers it from the highlight table: none (an
empty text) when there is no table, when it cannot be read, or when it holds no usable subject."""

from __future__ import annotations

import pytest

from backend.archive import Archive

from .helpers import HIGHLIGHTS, sample_archive


def subject_of(tmp_path, highlights) -> str:
    return Archive.from_folder(sample_archive(tmp_path, highlights=highlights)).subject()


def test_the_subject_of_an_archive_whose_highlight_table_has_one(tmp_path):
    assert subject_of(tmp_path, {**HIGHLIGHTS, "subject": "歌回"}) == "歌回"


@pytest.mark.parametrize("highlights", [
    None, "{not json", ["歌回"], HIGHLIGHTS, {**HIGHLIGHTS, "subject": ""}, {**HIGHLIGHTS, "subject": "  "},
    {**HIGHLIGHTS, "subject": 3}, {**HIGHLIGHTS, "subject": ["歌回"]},
], ids=["no table", "damaged", "not an object", "no subject", "empty", "blank", "a number", "a list"])
def test_an_archive_without_a_usable_subject_has_none(tmp_path, highlights):
    assert subject_of(tmp_path, highlights) == ""
