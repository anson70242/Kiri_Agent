"""A waiting row keeps its subject: the subject is fixed when the module is told and saved
with the job, so that a retry writes the same 项目类型 cell, still recognises a row an
earlier try wrote, and a restart or a deploy changes nothing about the rows that wait. Each
kind of row is still written once for a live in a tab, whatever its subject. Against a fake
Tencent Docs endpoint, a fake clock and a real groups store; made-up ids and links."""

from __future__ import annotations

import json

import pytest

from .source_record_fakes import FILE_ID, LINK, SPANS, TAB_ID
from .test_source_record_processed import EXPIRES, processed
from .test_source_record_retries import INTERVAL, setup, waiting
from .test_source_record_uploaded import uploaded

ROW = ["A", "2026/11/22", "战地6 录播", "今日はのんびり雑談するよ〜（有效至 2026/12/23）\n全部下载"]

TELLINGS = {"录播": processed, "网盘": uploaded}


def saved_before_subjects(**kw) -> dict:
    """A 录播 job as the version before subjects saved it: its row has no `subject`."""
    return {"tab": {"file_id": FILE_ID, "tab_id": TAB_ID},
            "row": {"kind": "录播", "streamer": "A", "date": "20261122", "title": "今日はのんびり雑談するよ〜",
                    "link": LINK, "expires": EXPIRES, "stream_id": "v1", "flash": False},
            "group": "向日葵字幕组", "id": "0123456789ab", "errors": 0, "next_try": 0.0, "inserted": False, **kw}


def ours(s) -> list[list[str]]:
    """The rows the module wrote (the typed rows start with 主播, the second row is 路灯表)."""
    return [r for r in s.tab.rows()[2:] if r and not r[0].startswith("主播")]


def test_a_retry_after_a_lost_answer_finds_the_row_by_its_subject_and_writes_no_second(tmp_path):
    s, clock, alerts = setup(tmp_path)
    rows = len(s.tab.rows())
    s.docs.fail("sheet.set_range_value", applied=True)  # the row is written, its answer lost
    processed(s.keeper, subject="战地6")
    s.settle()
    assert waiting(tmp_path)[0].errors == 1

    clock.t += INTERVAL
    s.settle()
    assert ours(s) == [ROW] and len(s.tab.rows()) == rows + 1
    assert s.docs.tools().count("sheet.insert_dimension") == 1
    assert waiting(tmp_path) == [] and alerts == []


def test_a_retry_fills_the_empty_row_with_the_subject_the_job_was_saved_with(tmp_path):
    s, clock, alerts = setup(tmp_path)
    rows = len(s.tab.rows())
    s.docs.fail("sheet.set_range_value")  # inserted and merged, then nothing written
    processed(s.keeper, subject="战地6")
    s.settle()
    assert s.tab.texts(2) == [] and waiting(tmp_path)[0].row.subject == "战地6"

    processed(s.keeper, subject="战地风云6")  # its analysis was run again: another subject by now
    clock.t += INTERVAL
    s.settle()
    assert ours(s) == [ROW] and len(s.tab.rows()) == rows + 1
    assert s.docs.tools().count("sheet.insert_dimension") == 1
    assert waiting(tmp_path) == [] and alerts == []


@pytest.mark.parametrize("kind", ["录播", "网盘"])
def test_a_live_told_again_with_another_subject_while_its_row_waits_gets_one_row(tmp_path, kind):
    s, _, _ = setup(tmp_path)
    TELLINGS[kind](s.keeper, subject="战地6")
    TELLINGS[kind](s.keeper, subject="联动 战地6")
    assert [j.row.subject for j in waiting(tmp_path)] == ["战地6"]
    s.settle()
    assert [r[2] for r in ours(s)] == [f"战地6 {kind}"]


@pytest.mark.parametrize("kind", ["录播", "网盘"])
def test_a_live_told_again_with_another_subject_after_its_row_was_written_gets_no_second_row(tmp_path, kind):
    s, _, _ = setup(tmp_path)
    TELLINGS[kind](s.keeper, subject="战地6")
    s.settle()
    before = s.tab.rows()
    TELLINGS[kind](s.keeper, subject="联动 战地6")
    s.settle()
    assert s.tab.rows() == before and waiting(tmp_path) == []


def test_a_jobs_file_saved_before_subjects_loads_and_its_row_is_written_with_the_kind_alone(tmp_path):
    s, _, alerts = setup(tmp_path)
    s.keeper.jobs.path.write_text(json.dumps([saved_before_subjects()], ensure_ascii=False), encoding="utf-8")
    s.settle()
    assert ours(s) == [[*ROW[:2], "录播", ROW[3]]]
    assert waiting(tmp_path) == [] and alerts == []


def test_a_job_saved_before_subjects_whose_row_was_written_and_its_answer_lost_writes_no_second(tmp_path):
    s, _, alerts = setup(tmp_path)
    s.tab.insert_dimension({"dimension_type": "row", "index": 2, "direction": "before"})
    s.tab.fill_row(2, ["A", "2026/11/22", "录播"])  # written by the version before subjects
    s.tab.merge(2, *SPANS[3])
    s.tab.put(2, SPANS[3][0], [{"text": "今日はのんびり雑談するよ〜（有效至 2026/12/23）\n"},
                               {"text": "全部下载", "link_url": LINK}])
    before = s.tab.rows()
    s.keeper.jobs.path.write_text(json.dumps([saved_before_subjects(errors=1, inserted=True)], ensure_ascii=False),
                                  encoding="utf-8")
    s.settle()
    assert s.tab.rows() == before
    assert waiting(tmp_path) == [] and alerts == []


def test_a_row_waiting_when_the_service_stops_is_written_with_its_subject_after_the_restart(tmp_path):
    s, clock, _ = setup(tmp_path)
    uploaded(s.keeper, subject="战地6")  # told, not written yet

    again, _, alerts = setup(tmp_path, s.docs, clock)  # the service started again on the same files
    again.settle()
    assert [r[2] for r in ours(again)] == ["战地6 网盘"]
    assert waiting(tmp_path) == [] and alerts == []


def test_a_half_written_row_is_finished_with_its_subject_after_a_restart(tmp_path):
    s, clock, _ = setup(tmp_path)
    rows = len(s.tab.rows())
    s.docs.fail("sheet.set_range_value")
    processed(s.keeper, subject="战地6")
    s.settle()

    again, _, alerts = setup(tmp_path, s.docs, clock)
    clock.t += INTERVAL
    again.settle()
    assert ours(again) == [ROW] and len(again.tab.rows()) == rows + 1
    assert waiting(tmp_path) == [] and alerts == []


@pytest.mark.parametrize("kind", ["录播", "网盘"])
def test_the_give_up_message_of_a_row_with_a_subject_names_the_kind_as_before(tmp_path, kind):
    s, clock, alerts = setup(tmp_path)
    s.docs.fail("sheet.get_cell_data", times=10)
    TELLINGS[kind](s.keeper, subject="战地6")
    for _ in range(3):
        s.settle()
        clock.t += INTERVAL
    (message,) = alerts
    assert f"项目类型：{kind}" in message.splitlines()
    assert "战地6" not in message


def test_rows_already_in_the_sheet_are_not_read_or_changed_by_a_row_with_a_subject(tmp_path):
    s, _, _ = setup(tmp_path)
    processed(s.keeper, stream_id="old")  # written before the live had a subject
    s.settle()
    before = s.tab.rows()
    s.docs.calls.clear()

    processed(s.keeper, subject="战地6")
    s.settle()
    assert s.tab.rows()[:2] == before[:2] and s.tab.rows()[3:] == before[2:]
    reads = [a for tool, a in s.docs.calls if tool == "sheet.get_cell_data"]
    assert reads and all(a["start_row"] == a["end_row"] == 0 for a in reads)  # the headers only


def test_a_subject_a_person_corrected_is_left_alone_and_not_taken_by_the_other_row(tmp_path):
    s, _, _ = setup(tmp_path)
    processed(s.keeper, subject="战地6")
    s.settle()
    s.tab.put(2, 4, "战地风云6 录播")  # an editor corrects the cell
    before = s.tab.rows()

    uploaded(s.keeper, subject="战地6")
    s.settle()
    assert s.tab.text(2, 4) == "战地6 网盘"
    assert s.tab.rows()[3:] == before[2:]  # the corrected row among them, as the editor left it
