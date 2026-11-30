"""Positive controls: the simulation reproduces the normal flow, and the existing controls work."""
import simbot


def test_unsigned_slack_event_is_rejected(sim):
    """Slack request signing is enforced (strength): a forged event gets 403."""
    r = simbot.send_event(sim.client, {"type": "message", "channel": "CGEN", "user": "UALICE",
                                       "text": "hi", "ts": "1.1"}, signed=False)
    assert r.status_code == 403


def test_drive_doc_is_ingested_and_answered_with_source(sim):
    """New Drive doc -> poll -> indexed -> DM question -> answer built from it, with a source button."""
    fid = sim.drive.add_doc("Battery handbook", "Battery cooling: use coolant zxq7canarybatt01 at 20 degrees.")
    sim.poll_drive()
    assert sim.index_contains("zxq7canarybatt01")

    post = sim.ask_bot("UALICE", "Which coolant do we use for battery cooling?")
    assert post is not None and "zxq7canarybatt01" in post["text"].lower()
    buttons = [e for b in (post.get("blocks") or []) for e in b.get("elements", []) if e.get("url")]
    assert any(fid in e["url"] for e in buttons), "source button should link the Drive doc"


def test_slack_poll_only_reads_channels_the_bot_was_added_to(sim):
    """Channel opt-in works (strength): the bot cannot read a public channel it is not a member of."""
    sim.slack.add_channel("COPT", "not-opted-in", members={"UALICE"}, bot_member=False)
    sim.slack.post("COPT", "UALICE", "zxq7canaryoptout01 secret plan")
    sim.slack.post("CGEN", "UALICE", "zxq7canaryoptin01 general info")
    sim.poll_slack()
    assert sim.index_contains("zxq7canaryoptin01")
    assert not sim.index_contains("zxq7canaryoptout01")
