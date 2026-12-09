"""A failed upload to the drive leaves, in the log, what the drive's CLI said last before it
failed: the upload runs with the CLI's `--verbose`, whose lines give each request's time and
speed. Run through the fake CLI.

The verbose lines here are the real CLI's (1.0.25), read on the server on 2026-12-09 from an
upload of a 6 MB file that went through at 59 KB/s (ids, hashes and addresses invented).
Not seen: the verbose lines of an upload that failed, and of one sent in parts (a file of
that size went in one request); the failure's own lines are the ones of ticket 01.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from backend import quark
from backend.drive import DriveFailed

from .quark_fakes import FOLDER_ID, UPLOAD_DELETED, FakeCli, create_folder, upload_failed, uploaded

NAME = "【待轴】第3话.mp4"
FOLDER = "某字幕组/剪辑"
TOKEN = "dGhpcyBpcyBhIHNpZ25hdHVyZSBub2JvZHkgc2hvdWxkIHNlZQ"
ADDRESS = f"https://ul-sz.pds.quark.cn/upload/part?partNumber=1&signature={TOKEN}"

VERBOSE = [
    "[DEBUG][TraceManager] TraceManager accessToken cached",
    "[INFO][QKOPManager] SDK initialized, env=production, baseUrl=https://open-api-drive.quark.cn",
    "\x1b[34m[INFO] 上传文件: 【待轴】第3话.mp4\x1b[39m",
    "[DEBUG][UploadManager] Task 11111111-2222-3333-4444-555555555555 state -> HASHING",
    "[DEBUG][FormUploadStrategy] Step 1: Calculating file hash",
    f"[NodeNetworkAdapter] POST {ADDRESS} request: bodySize=629B",
    f"[DEBUG][FormUploadStrategy] Headers prepared, authorization={TOKEN}...",
    "[DEBUG][UploadApi] uploadPre response: 618ms, partSize=4.0MB, finish=false, urlCount=1",
    "[DEBUG][UploadManager] Task 11111111-2222-3333-4444-555555555555 state -> UPLOADING",
    "[NodeNetworkAdapter] PUT chunk done: status=200, 98803ms, 59.3KB/s",
]
TIMED_OUT = upload_failed(-1, "ACK timeout for batch 0 (>60000ms)")


@pytest.fixture
def cli(monkeypatch):
    fake = FakeCli({"create-folder": [create_folder()], "upload delete": [UPLOAD_DELETED]})
    monkeypatch.setattr(quark, "run_cli", fake)
    return fake


@pytest.fixture
def local(tmp_path):
    path = tmp_path / "group-files" / NAME
    path.parent.mkdir()
    path.write_bytes(b"video")
    return path


def drive(tmp_path):
    return quark.Quark(Path("/data/quark/scripts/quark-drive.cjs"), tmp_path / "downloads")


def logged(caplog) -> str:
    """Everything the Quark module logged as a warning."""
    return "\n".join(r.getMessage() for r in caplog.records if r.name == "backend.quark" and r.levelno >= logging.WARNING)


def failing_put(tmp_path, cli, local, caplog, said: list[str]) -> str:
    """The log's warnings after an upload during which the CLI said `said`, then failed."""
    cli.answers["upload"] = said + TIMED_OUT
    with caplog.at_level(logging.INFO), pytest.raises(DriveFailed, match="ACK timeout"):
        drive(tmp_path).put_file(local, FOLDER)
    return logged(caplog)


def test_a_failed_upload_leaves_what_the_cli_said_last_in_the_log(tmp_path, cli, local, caplog):
    log = failing_put(tmp_path, cli, local, caplog, VERBOSE)

    assert NAME in log
    assert "[NodeNetworkAdapter] PUT chunk done: status=200, 98803ms, 59.3KB/s" in log
    assert "[DEBUG][UploadApi] uploadPre response: 618ms, partSize=4.0MB, finish=false, urlCount=1" in log


def test_the_logged_lines_carry_no_address_no_token_and_no_colour(tmp_path, cli, local, caplog):
    log = failing_put(tmp_path, cli, local, caplog, VERBOSE)

    assert TOKEN not in log and "https://" not in log and "quark.cn" not in log and "\x1b" not in log
    assert "[INFO] 上传文件: 【待轴】第3话.mp4" in log  # the line is kept, without its colour
    assert "request: bodySize=629B" in log  # and the request's line, without its address


def test_only_the_last_lines_are_kept_and_a_long_one_is_cut(tmp_path, cli, local, caplog):
    said = [f"[DEBUG][MultipartUploadStrategy] part {n} done" for n in range(1, 501)] + ["x" * 20 + " y" * 2000]

    log = failing_put(tmp_path, cli, local, caplog, said)

    assert "part 500 done" in log and "part 462 done" in log and "part 461 done" not in log  # the last 40 lines
    assert max(len(line) for line in log.splitlines()) <= 301


def test_the_upload_runs_with_the_clis_verbose_and_a_good_one_logs_none_of_it(tmp_path, cli, local, caplog):
    cli.answers["upload"] = VERBOSE + uploaded(NAME, 5)

    with caplog.at_level(logging.INFO):
        assert drive(tmp_path).put_file(local, FOLDER) == f"{FOLDER}/{NAME}"

    assert cli.commands()[-1] == ["upload", str(local), "--parent-fid", FOLDER_ID, "--verbose"]
    assert "PUT chunk done" not in caplog.text and "TraceManager" not in caplog.text


# ---- a traffic peak ----

def test_an_upload_too_slow_for_the_cli_fails_as_a_likely_traffic_peak(tmp_path, cli, local):
    cli.answers["upload"] = TIMED_OUT  # the CLI's words on 2026-11-19 (batch 900) and 2026-12-09 (batch 0)

    with pytest.raises(DriveFailed) as failed:
        drive(tmp_path).put_file(local, FOLDER)

    assert str(failed.value) == "疑似流量高峰：ACK timeout for batch 0 (>60000ms)（-1）"


def test_another_failure_is_not_put_down_to_a_traffic_peak(tmp_path, cli, local):
    cli.answers["upload"] = upload_failed(32003, "空间不足")

    with pytest.raises(DriveFailed) as failed:
        drive(tmp_path).put_file(local, FOLDER)

    assert str(failed.value) == "空间不足（32003）"


def test_the_clis_trace_bookkeeping_does_not_push_the_useful_lines_out(tmp_path, cli, local, caplog):
    # After a failure the CLI prints some twenty lines of its trace reporting (seen on the server, 2026-12-09).
    trace = ["[DEBUG][TraceManager] TraceManager setGlobalVars: global.dim_3=371dfb, tracer=cli_command_wild",
             "[DEBUG][TraceManager] TraceManager accessToken cached",
             "[DEBUG][TraceManager] Span started: cli_upload (tracer=cli_command_wild)"] * 20

    log = failing_put(tmp_path, cli, local, caplog, VERBOSE + ["[ERROR] ACK timeout for batch 0 (>60000ms)"] + trace)

    assert "PUT chunk done: status=200, 98803ms, 59.3KB/s" in log and "[ERROR] ACK timeout for batch 0" in log
    assert "TraceManager" not in log
