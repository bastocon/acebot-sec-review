from simbot import require
"""Theme 3: save-to-Drive requires a human click; saved summaries flow back into the index."""
import time

import simbot


def _wait(pred, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.1)
    return False


def test_model_can_only_propose_saving(sim):
    """Strength: a tool call only posts Yes/No buttons; nothing is written to Drive."""
    sim.llm.queue_tool_call("want_to_save")
    post = sim.ask_bot("UALICE", "Our final decision: we switch to the new motor controller.")
    texts = [p.get("text", "") for p in sim.slack.bot_posts()]
    assert any("save a summary" in t for t in texts)
    assert post["text"] == "Waiting for confirmation..."
    assert not [c for c in sim.drive.calls if c[0] == "files.create"]


def test_confirmed_summary_is_written_and_reingested(sim):
    """Observation: after 'Yes', the LLM summary is written to Drive and indexed on the next poll,
    i.e. model output becomes retrievable context for everyone."""
    sim.llm.queue_tool_call("want_to_save")
    sim.ask_bot("UALICE", "Decision zxq7canarysave01: we switch to the new motor controller.")
    prompt = [p for p in sim.slack.bot_posts() if "save a summary" in p.get("text", "")][-1]
    msg_ts = sim.slack.messages[prompt["channel"]][-2]["ts"]   # the thread the buttons belong to
    r = simbot.send_interaction(sim.client, {
        "type": "block_actions", "user": {"id": "UALICE"}, "channel": {"id": prompt["channel"]},
        "message": {"ts": msg_ts, "thread_ts": prompt.get("thread_ts")},
        "actions": [{"action_id": "save_summary_yes", "value": "yes"}]})
    assert r.status_code == 200
    assert _wait(lambda: any(c[0] == "files.create" and c[1].endswith(".txt") for c in sim.drive.calls))
    sim.poll_drive()
    assert sim.index_contains("zxq7canarysave01")
