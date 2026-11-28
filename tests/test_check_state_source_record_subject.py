"""The deploy check and the subjects of rows waiting: it reads a jobs file whose rows have
subjects (this version's) and one whose rows have none (saved before subjects), reports
neither as damaged, waits for neither and leaves both as they are. Made-up ids and links."""

from __future__ import annotations

import json

import pytest

from backend import check_state
from backend.notify.qq import SourceRecordSheet

from .source_record_fakes import FILE_ID, TAB_ID, make
from .test_check_state import files, qq_on, write_config  # noqa: F401  (qq_on is a fixture)
from .test_source_record_processed import processed, store
from .test_source_record_waiting_subject import saved_before_subjects


def with_subjects(data) -> None:
    s = make(groups=store(data, ("G1", {"streamers": ["A"], "source_record_sheet": SourceRecordSheet(FILE_ID, TAB_ID)})))
    processed(s.keeper, stream_id="v1", subject="战地6")
    processed(s.keeper, stream_id="v2", subject="杂谈会限")
    assert "杂谈会限" in s.keeper.jobs.path.read_text(encoding="utf-8")


def without_subjects(data) -> None:
    data.mkdir()
    jobs = [saved_before_subjects(errors=1, inserted=True)]
    (data / "source_record_jobs.json").write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("jobs", [with_subjects, without_subjects], ids=["with subjects", "without subjects"])
def test_a_jobs_file_with_or_without_subjects_is_read_and_does_not_hold_a_deploy(tmp_path, qq_on, capsys,  # noqa: F811
                                                                                 jobs):
    cfg = write_config(tmp_path)
    data = tmp_path / "data"
    jobs(data)
    before = files(data)
    assert "source_record_jobs.json" in before

    assert check_state.main(["--config", str(cfg), "--require-idle"]) == 0
    out = capsys.readouterr().out
    assert "状态文件正常" in out and "source_record_jobs.json" not in out
    assert files(data) == before
