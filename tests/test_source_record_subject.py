"""A live's subject in its rows: told with a subject, the module writes the 项目类型 cell as the
subject, one space and the row's kind (`战地6 录播`, later `战地6 网盘`); told without one, the
cell is the kind alone, as before. Against a fake Tencent Docs endpoint and a real groups
store; made-up ids and links."""

from __future__ import annotations

import pytest

from backend.notify.qq import SourceRecordSheet

from .source_record_fakes import FILE_ID, TAB_ID, make
from .test_source_record_flash_link import flashed
from .test_source_record_processed import processed, store
from .test_source_record_uploaded import uploaded

SHEET = SourceRecordSheet(FILE_ID, TAB_ID)
RECORDING = ("G1", {"name": "向日葵字幕组", "streamers": ["A"], "source_record_sheet": SHEET})
TELLINGS = {"录播": processed, "网盘": uploaded, "闪传": flashed}


@pytest.mark.parametrize(("telling", "cell"), [("录播", "战地6 录播"), ("网盘", "战地6 网盘"), ("闪传", "战地6 录播")])
def test_a_row_told_with_a_subject_has_the_subject_a_space_and_the_kind(tmp_path, telling, cell):
    s = make(groups=store(tmp_path, RECORDING))
    TELLINGS[telling](s.keeper, subject="战地6")
    s.settle()
    assert s.tab.texts(2)[:3] == ["A", "2026/11/22", cell]


@pytest.mark.parametrize(("telling", "cell"), [("录播", "录播"), ("网盘", "网盘"), ("闪传", "录播")])
def test_a_row_told_without_a_subject_has_the_kind_alone(tmp_path, telling, cell):
    s = make(groups=store(tmp_path, RECORDING))
    TELLINGS[telling](s.keeper, subject="")
    s.settle()
    assert s.tab.texts(2)[:3] == ["A", "2026/11/22", cell]


def test_both_rows_of_a_live_carry_its_subject(tmp_path):
    s = make(groups=store(tmp_path, RECORDING))
    processed(s.keeper, subject="联动 APEX")
    s.settle()
    uploaded(s.keeper, subject="联动 APEX")
    s.settle()
    assert [s.tab.text(r, 4) for r in (2, 3)] == ["联动 APEX 网盘", "联动 APEX 录播"]
