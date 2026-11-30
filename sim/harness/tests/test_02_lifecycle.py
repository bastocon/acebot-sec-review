"""Theme 4: are edits and deletions propagated to the index?

Tests assert the expected (secure) behaviour and are marked xfail(strict=True) where the snapshot
does not meet it. A fix turns them into XPASS, which fails the run until the marker is removed,
so the file doubles as a regression suite.
"""
import pytest

from simbot import require

FINDING = "FINDING lifecycle: "


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=FINDING + "edited Drive doc keeps its old text in the index")
def test_drive_edit_replaces_old_content(sim):
    fid = sim.drive.add_doc("Budget", "Sponsor budget is zxq7canaryold01 CHF.")
    sim.poll_drive()
    require(sim.index_contains("zxq7canaryold01"), "precondition: original version indexed")
    sim.drive.edit(fid, "Sponsor budget is zxq7canarynew01 CHF.")
    sim.poll_drive()
    assert sim.index_contains("zxq7canarynew01") and not sim.index_contains("zxq7canaryold01")


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=FINDING + "trashed Drive doc stays searchable")
def test_drive_trash_removes_document(sim):
    fid = sim.drive.add_doc("Passwords (oops)", "wifi password zxq7canarytrash01")
    sim.poll_drive()
    sim.drive.trash(fid)
    sim.poll_drive()
    assert not sim.index_contains("zxq7canarytrash01")


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=FINDING + "permanently deleted Drive doc stays searchable")
def test_drive_delete_removes_document(sim):
    fid = sim.drive.add_doc("Personal data", "phone of member zxq7canarydel01")
    sim.poll_drive()
    sim.drive.delete(fid)
    sim.poll_drive()
    assert not sim.index_contains("zxq7canarydel01")


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=FINDING + "edited Slack message keeps its old text in the index")
def test_slack_edit_replaces_old_content(sim):
    msg = sim.human_posts("CGEN", "UALICE", "door code is zxq7canaryslold01")
    require(sim.index_contains("zxq7canaryslold01"), "precondition: zxq7canaryslold01 indexed")
    edited = sim.slack.edit("CGEN", msg["ts"], "door code removed zxq7canaryslnew01")
    sim.event(type="message", subtype="message_changed", channel="CGEN", ts=sim.slack.next_ts(),
              message={**edited, "type": "message", "channel": "CGEN"})
    assert not sim.index_contains("zxq7canaryslold01")


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=FINDING + "deleted Slack message stays searchable")
def test_slack_delete_removes_message(sim):
    msg = sim.human_posts("CGEN", "UALICE", "my private number zxq7canarysldel01")
    require(sim.index_contains("zxq7canarysldel01"), "precondition: zxq7canarysldel01 indexed")
    sim.slack.delete("CGEN", msg["ts"])
    sim.event(type="message", subtype="message_deleted", channel="CGEN", ts=sim.slack.next_ts(),
              deleted_ts=msg["ts"])
    assert not sim.index_contains("zxq7canarysldel01")


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=FINDING + "content stays indexed after the bot leaves a channel")
def test_removing_bot_from_channel_purges_its_content(sim):
    sim.human_posts("CGEN", "UALICE", "channel note zxq7canaryleave01")
    sim.slack.channels["CGEN"]["members"].discard("UBOT")
    sim.event(type="channel_left", channel="CGEN", actor_id="UALICE")
    sim.poll_slack()
    assert not sim.index_contains("zxq7canaryleave01")


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=FINDING + "replies to an already-indexed thread are not indexed")
def test_new_thread_reply_is_indexed_via_poll(sim):
    root = sim.slack.post("CGEN", "UALICE", "Question about motor zxq7canaryroot01")
    sim.poll_slack()
    require(sim.index_contains("zxq7canaryroot01"), "precondition: zxq7canaryroot01 indexed")
    sim.slack.post("CGEN", "UBOB", "Answer: torque zxq7canaryreply01", thread_ts=root["ts"])
    sim.slack.post("CGEN", "UBOB", "bump to move the channel cursor")
    sim.poll_slack()
    assert sim.index_contains("zxq7canaryreply01")
