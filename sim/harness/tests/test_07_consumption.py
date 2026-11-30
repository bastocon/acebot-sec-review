"""Unbounded consumption / denial of service by a single member (OWASP LLM10).

There is no per-user limit anywhere in the bot. The only limits are in the search API, and they count per
token, i.e. for the whole bot: one member can use up the budget for everybody.
"""
import pytest

import simbot
from simbot import require

SEARCH_LIMIT = 60   # /search: 60 requests per minute per token (app.py)
UPSERT_LIMIT = 30   # /chunks/upsert: 30 requests per minute per token


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="FINDING consumption: one member's questions exhaust the shared search limit for everyone")
def test_one_member_cannot_starve_others_of_answers(sim):
    sim.drive.add_doc("Battery handbook", "Max cell temperature is 60 degrees zxq7canarydos01.")
    sim.poll_drive()
    simbot.search_api("/__sim/reset_rate_limits")
    sim.slack.add_user("UMAL", "Mallory Member")
    for i in range(SEARCH_LIMIT):                        # one member, one minute, no limit on the bot side
        sim.ask_bot("UMAL", f"question {i}")
    require(len(sim.llm.requests) >= SEARCH_LIMIT, "precondition: every spam question reached the model")
    post = sim.ask_bot("UALICE", "What is the max cell temperature?")
    assert "zxq7canarydos01" in (post or {}).get("text", "").lower()


def test_every_question_is_a_paid_model_call_without_cap(sim):
    """Observation: no per-user quota and no max_tokens; every DM becomes a model call."""
    sim.slack.add_user("UMAL", "Mallory Member")
    for i in range(20):
        sim.ask_bot("UMAL", f"write a very long essay number {i}")
    assert len(sim.llm.requests) == 20
    assert all("max_tokens" not in r and "max_completion_tokens" not in r for r in sim.llm.requests)


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="FINDING consumption: flooding a channel makes ingestion of other content fail for good")
def test_channel_flood_does_not_lose_other_documents(sim):
    simbot.search_api("/__sim/reset_rate_limits")
    sim.slack.add_user("UMAL", "Mallory Member")
    sim.slack.channels["CGEN"]["members"].add("UMAL")
    for i in range(UPSERT_LIMIT):                        # each message is ingested immediately (event-based)
        sim.human_posts("CGEN", "UMAL", f"spam message {i}")
    sim.drive.add_doc("Race strategy", "Pit stop plan zxq7canaryflood01.")
    sim.poll_drive()                                      # upsert rejected (429), error swallowed
    simbot.search_api("/__sim/reset_rate_limits")         # a minute later: limits recovered
    sim.poll_drive()                                      # change feed has moved on, nothing is retried
    assert sim.index_contains("zxq7canaryflood01")
