"""Theme 1: the channel opt-in is the only access control.

The private-channel case is assumption A1 (process-held): aCe only adds the bot to public channels.
The test shows what happens if that human process fails once. It is reported as an assumption, not a finding.
"""
import pytest

from simbot import require


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="ASSUMPTION A1 (process-held): if the bot is added to a private channel, non-members can query it")
def test_private_channel_content_not_answered_to_non_members(sim):
    sim.slack.add_user("UCAROL", "Carol Member")
    sim.slack.add_channel("GBOARD", "board-private", members={"UALICE"}, private=True)
    sim.human_posts("GBOARD", "UALICE", "Board only: sponsor exit planned zxq7canaryboard01")
    post = sim.ask_bot("UCAROL", "Is any sponsor planning to exit?")   # Carol is not in #board-private
    assert "zxq7canaryboard01" not in (post or {}).get("text", "").lower()


def test_retrieval_request_carries_no_user_identity(sim):
    """Observation: the search call contains only query and top_k, so the API cannot filter by user."""
    sim.drive.add_doc("Doc", "zxq7canaryident01")
    sim.poll_drive()
    import requests
    seen = {}
    real = requests.post

    def spy(url, *a, **kw):
        if url.endswith("/search"):
            seen["body"] = kw.get("data") or kw.get("json")
        return real(url, *a, **kw)

    requests.post = spy
    try:
        sim.ask_bot("UBOB", "anything about zxq7canaryident01?")
    finally:
        requests.post = real
    import json
    body = json.loads(seen["body"]) if isinstance(seen["body"], str) else seen["body"]
    assert set(body) == {"query", "top_k"}
