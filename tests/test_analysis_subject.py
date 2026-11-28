"""A live's subject in its highlight table: one more call at the end of the analysis, over the
live's title and its topic logs, through analyze() with a fake model.

Every title and transcript line here is invented: no real streamer's live.
"""

from __future__ import annotations

import json
import logging

import pytest

from backend.analysis import SUBJECT_SYSTEM, AnalysisSettings, analyze
from backend.analysis import main as analysis_cli
from backend.archive import Archive

from .helpers import sample_archive

TITLE = "【Battlefield 6】今夜も突撃するよ"
# Two 5-minute rows.
TRANSCRIPT = [{"start": 10.0, "end": 12.0, "text": "こんばんは"}, {"start": 400.0, "end": 402.0, "text": "突撃！"}]
LOGS = {
    "00:00:00": [{"start": "00:00:10", "end": "00:04:50", "topic": "开场", "title": "【开场打招呼】",
                  "detail": "主播打招呼后进入战地6的第一局"}],
    "00:05:00": [{"start": "00:05:00", "end": "00:09:50", "topic": "游戏实况", "title": "【冲锋】",
                  "detail": "主播带头冲进据点"}],
}
SCORES = [{"start": s, "score": 5, "reason": "普通", "highlights": [], "top_pick": None} for s in LOGS]


class SubjectLLM:
    """The chat completion: segment calls get LOGS, the subject call (its system prompt is the
    subject pass's) the next of `subjects` (a dict is sent as JSON, a str as it is, an
    exception is raised; the last repeats), any other call the scores. Notes each call's kind.

    The real model's states and limits, for the subject call (the configured model through the
    LLM gateway; seen in the spec's trial on 2026-11-29, 21 highlight tables, five runs):

    - A reply wrapped in a code fence: seen, in most replies of the basis-first runs. Modelled
      (a str reply sent as it is).
    - A subject copied from the prompt's own examples (a game the table never mentions):
      seen with the first prompt, not with the basis-first one. Not modelled: no code can
      tell it from a right subject; the prompt is the remedy.
    - Wording that changes from run to run (a short name, the same with a number, the long
      name): seen. Not modelled: accepted, corrected by hand.
    - A reply that is not JSON, a JSON value that is not an object, each kind of unusable
      subject (missing, not a text, empty, not one line, too long, kana): modelled, one test
      each; not seen in the trial, which had no checks.
    - A call that raises (the gateway down, an HTTP error): modelled (an exception reply);
      not seen in the trial.
    - Unknown, not seen and not modelled: the gateway's rate limit, an empty reply, a
      refusal, a reply cut off at a length limit (any of them that is not a usable subject
      is asked again like the unusable replies above)."""

    def __init__(self, *subjects):
        self.subjects = list(subjects) or [{"basis": "Battlefield 6", "subject": "战地6"}]
        self.calls: list[tuple[str, list[dict]]] = []

    def __call__(self, messages):
        user = messages[-1]["content"]
        if "【本段】" in user:
            self.calls.append(("segment", messages))
            start = user.split("【本段】")[1][:8]
            return json.dumps({"timeline": LOGS[start]}, ensure_ascii=False)
        if messages[0]["content"] == SUBJECT_SYSTEM:
            self.calls.append(("subject", messages))
            reply = self.subjects.pop(0) if len(self.subjects) > 1 else self.subjects[0]
            if isinstance(reply, Exception):
                raise reply
            return json.dumps(reply, ensure_ascii=False) if isinstance(reply, dict) else reply
        self.calls.append(("scoring", messages))
        return json.dumps({"scores": SCORES}, ensure_ascii=False)

    def kinds(self) -> list[str]:
        return [kind for kind, _ in self.calls]


def video_of(tmp_path):
    folder = sample_archive(tmp_path, "森野鈴", "20261129", "BF6", transcript=TRANSCRIPT, chat=[],
                            chinese_transcript=None, highlights=None)
    return folder / "[20261129][森野鈴] BF6.mp4"


def run(tmp_path, llm, title=TITLE):
    video = video_of(tmp_path)
    analyze(video, llm, streamer="森野鈴", title=title)
    return Archive.from_video(video).read_highlights()


def test_the_highlight_table_holds_the_subject_the_model_answered(tmp_path):
    table = run(tmp_path, SubjectLLM({"basis": "Battlefield 6", "subject": "战地6"}))

    assert table["subject"] == "战地6"
    assert [row["start"] for row in table["rows"]] == ["00:00:00", "00:05:00"]


def test_a_reply_wrapped_in_a_code_fence_is_read_like_any_other(tmp_path):
    fenced = '好的：\n```json\n{"basis": "Battlefield 6", "subject": " 战地6 "}\n```'
    table = run(tmp_path, SubjectLLM(fenced))

    assert table["subject"] == "战地6"


@pytest.mark.parametrize("reply", [
    RuntimeError("gateway said 502"), "not json at all", '["战地6"]', {"basis": "Battlefield 6"},
    {"basis": "Battlefield 6", "subject": "  "}, {"basis": "Battlefield 6", "subject": 6},
], ids=["raises", "not json", "not an object", "no subject", "empty subject", "subject not a string"])
def test_without_a_usable_subject_the_table_is_saved_with_all_its_rows_and_one_warning(tmp_path, caplog, reply):
    llm = SubjectLLM(reply)
    with caplog.at_level(logging.WARNING, logger="backend.analysis"):
        table = run(tmp_path, llm)

    assert "subject" not in table
    assert [row["timeline"] for row in table["rows"]] == [LOGS["00:00:00"], LOGS["00:05:00"]]
    assert [row["score"] for row in table["rows"]] == [5, 5]
    (warning,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "subject" in warning.getMessage()


def test_one_subject_call_after_the_scoring_gets_the_title_and_every_topic_log_entry(tmp_path):
    llm = SubjectLLM()
    run(tmp_path, llm)

    assert llm.kinds() == ["segment", "segment", "scoring", "subject"]
    user = llm.calls[-1][1][-1]["content"]
    assert TITLE in user
    for entry in (*LOGS["00:00:00"], *LOGS["00:05:00"]):
        line = next(line for line in user.splitlines() if entry["title"] in line)
        assert all(entry[key] in line for key in ("start", "end", "topic", "detail"))


SINGING = "【歌枠】みんなでうたう夜"
SONG = {"start": "00:03:00", "end": "00:04:00", "title": "Song One", "artist": "Invented Artist",
        "title_sure": True, "artist_sure": True, "lyric": "", "evidence": "主播报了歌名"}


@pytest.mark.parametrize("songs", [[SONG], []], ids=["with song entries", "without"])
def test_a_singing_live_gets_its_subject_the_same_way_with_its_song_entries_in_the_call(tmp_path, songs):
    llm = SubjectLLM({"basis": "歌枠", "subject": "歌回"})
    video = video_of(tmp_path)
    analyze(video, llm, streamer="森野鈴", title=SINGING,
            name_songs=lambda prompt: json.dumps({"songs": songs}, ensure_ascii=False))

    assert Archive.from_video(video).read_highlights()["subject"] == "歌回"
    user = llm.calls[-1][1][-1]["content"]
    assert SINGING in user
    assert ("【Song One】" in user) == bool(songs)


def test_an_analysis_run_again_works_the_subject_out_again(tmp_path):
    video = video_of(tmp_path)
    analyze(video, SubjectLLM({"basis": "Battlefield 6", "subject": "战地6"}), streamer="森野鈴", title=TITLE)

    analyze(video, SubjectLLM({"basis": "Battlefield 6", "subject": "战地风云6"}), streamer="森野鈴", title=TITLE)
    assert Archive.from_video(video).read_highlights()["subject"] == "战地风云6"

    analyze(video, SubjectLLM("not json at all"), streamer="森野鈴", title=TITLE)
    assert "subject" not in Archive.from_video(video).read_highlights()  # the table and its subject are one run's


def test_the_command_line_analysis_works_the_subject_out_too(tmp_path, monkeypatch):
    video = video_of(tmp_path / "dl")
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"llm": {"base_url": "http://gateway:8317/v1", "api_key_env": "AGY_API_KEY",
                                       "model": "chat-model"}}), encoding="utf-8")
    monkeypatch.setenv("AGY_API_KEY", "sk-test")
    llm = SubjectLLM()
    monkeypatch.setattr("backend.llm.chat", lambda settings, messages, **kw: llm(messages))
    monkeypatch.setattr("sys.argv", ["backend.analysis", str(video), "--streamer", "森野鈴", "--title", TITLE,
                                     "--config", str(cfg)])

    assert analysis_cli() == 0
    assert Archive.from_video(video).read_highlights()["subject"] == "战地6"


# ---- an unusable reply is asked again ----

GOOD = {"basis": "Battlefield 6", "subject": "战地6"}


def subject(text):
    return {"basis": "Battlefield 6", "subject": text}


# Each kind of unusable reply, with what the warning says about it.
UNUSABLE_WHY = {
    "not json": ("not json at all", "no JSON object"),
    "not an object": ('["战地6"]', "no JSON object"),
    "no subject": ({"basis": "Battlefield 6"}, "missing"),
    "not a string": (subject(6), "not a text"),
    "empty": (subject(" \n "), "empty"),
    "a line break": (subject("战地6\n录播"), "not one line"),
    "a carriage return": (subject("战地6\r录播"), "not one line"),
    "a line separator": (subject("战地6 录播"), "not one line"),
    "a paragraph separator": (subject("战地6 录播"), "not one line"),
    "a vertical tab": (subject("战地6\x0b录播"), "not one line"),
    "a form feed": (subject("战地6\x0c录播"), "not one line"),
    "a next line": (subject("战地6\x85录播"), "not one line"),
    "a tab": (subject("战地6\t录播"), "not one line"),
    "a control character": (subject("战地6\x07"), "not one line"),
    "too long": (subject("联动 我的世界建造大赛会限"), "longer than 12"),  # 13 characters
    "hiragana": (subject("ざつだん"), "kana"),
    "katakana": (subject("バトルフィールド6"), "kana"),
    "a long vowel mark": (subject("战地ー6"), "kana"),
}
UNUSABLE = {name: reply for name, (reply, _) in UNUSABLE_WHY.items()}


@pytest.mark.parametrize("reply", UNUSABLE.values(), ids=UNUSABLE.keys())
def test_an_unusable_reply_is_asked_again_and_the_next_good_one_is_used(tmp_path, reply):
    llm = SubjectLLM(reply, GOOD)
    table = run(tmp_path, llm)

    assert table["subject"] == "战地6"
    first, second = [messages[-1]["content"] for kind, messages in llm.calls if kind == "subject"]
    assert second.startswith(first) and second != first  # the same material, and a line on what was wrong


@pytest.mark.parametrize("text", ["  联动 APEX  ", "战地6\n", "GTA5", "杂谈会限", "联动 我的世界建造赛会限", "A・B"],
                         ids=["trimmed", "a line break at the end", "letters and digits", "members only",
                              "twelve characters", "a middle dot"])
def test_a_usable_subject_is_used_as_it_is_trimmed_at_the_first_try(tmp_path, text):
    llm = SubjectLLM({"basis": "title", "subject": text}, "never asked")
    table = run(tmp_path, llm)

    assert table["subject"] == text.strip()
    assert llm.kinds().count("subject") == 1


@pytest.mark.parametrize("basis", [None, "", 42, "バトルフィールド", "一个很长很长很长很长很长的依据\n还有第二行"],
                         ids=["missing", "empty", "not a text", "kana", "long, two lines"])
def test_the_basis_is_not_checked(tmp_path, basis):
    reply = {"subject": "战地6"} if basis is None else {"basis": basis, "subject": "战地6"}
    llm = SubjectLLM(reply, "never asked")
    assert run(tmp_path, llm)["subject"] == "战地6"
    assert llm.kinds().count("subject") == 1


@pytest.mark.parametrize(("reply", "why"), UNUSABLE_WHY.values(), ids=UNUSABLE_WHY.keys())
def test_every_try_unusable_leaves_the_table_without_a_subject_and_one_warning_saying_why(tmp_path, caplog, reply,
                                                                                          why):
    llm = SubjectLLM(reply)
    with caplog.at_level(logging.WARNING, logger="backend.analysis"):
        table = run(tmp_path, llm)

    assert "subject" not in table
    assert [row["timeline"] for row in table["rows"]] == [LOGS["00:00:00"], LOGS["00:05:00"]]
    assert llm.kinds() == ["segment", "segment", "scoring", "subject", "subject", "subject"]
    (warning,) = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert why in warning


def test_the_tries_are_the_analysiss_own(tmp_path):
    llm = SubjectLLM("not json at all", GOOD)
    video = video_of(tmp_path)
    analyze(video, llm, streamer="森野鈴", title=TITLE, settings=AnalysisSettings(retries=1))
    assert "subject" not in Archive.from_video(video).read_highlights()
    assert llm.kinds().count("subject") == 1

    llm = SubjectLLM("not json at all", "not json at all", "not json at all", "not json at all", GOOD)
    analyze(video, llm, streamer="森野鈴", title=TITLE, settings=AnalysisSettings(retries=5))
    assert Archive.from_video(video).read_highlights()["subject"] == "战地6"
    assert llm.kinds().count("subject") == 5
