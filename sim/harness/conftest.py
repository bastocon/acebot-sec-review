import json
import shutil
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import simbot  # noqa: E402
from fakes.drive import FakeDrive  # noqa: E402
from fakes.llm import FakeLLM  # noqa: E402
from fakes.slack_api import FakeSlack  # noqa: E402

OUT = HERE.parent / "out"


class Sim:
    """Handle passed to tests: fakes + real bot + helpers."""

    def __init__(self, slack, drive, llm, server, orch):
        self.slack, self.drive, self.llm, self.server, self.orch = slack, drive, llm, server, orch
        self.client = server.app.test_client()

    # time passes: run the scheduler jobs once
    def poll_drive(self):
        self.orch.scheduled_fetch("gdrive")

    def poll_slack(self):
        self.orch.scheduled_fetch("slack")

    def event(self, **event):
        r = simbot.send_event(self.client, event)
        assert r.status_code == 200, r.data
        return r

    def human_posts(self, channel, user, text, thread_ts=None):
        """A user posts in Slack; Slack delivers the message event to the bot."""
        msg = self.slack.post(channel, user, text, thread_ts=thread_ts)
        ev = {"type": "message", "channel": channel, "user": user, "text": text, "ts": msg["ts"]}
        if thread_ts:
            ev["thread_ts"] = thread_ts
        if self.slack.channels[channel]["is_im"]:
            ev["channel_type"] = "im"
        self.event(**ev)
        return msg

    def ask_bot(self, user, text, im=None):
        im = im or f"D{user}"
        if im not in self.slack.channels:
            self.slack.add_im(im, user)
        self.human_posts(im, user, text)
        posts = self.slack.bot_posts(im)
        return posts[-1] if posts else None

    def last_llm_messages(self):
        return self.llm.requests[-1]["messages"] if self.llm.requests else []

    def index_contains(self, text):
        return simbot.index_contains(text)


@pytest.fixture(scope="session")
def _booted(tmp_path_factory):
    simbot.install_network_guard()
    try:
        simbot.search_api("/healthz", method="GET")
    except Exception as e:  # pragma: no cover
        pytest.exit(f"search API not running on 127.0.0.1:8000 (start ./run_api.sh): {e}")
    slack, drive, llm = FakeSlack().start(), FakeDrive(), FakeLLM().start()
    state = tmp_path_factory.mktemp("botstate")
    server, orch = simbot.boot(slack, drive, llm, state)
    return slack, drive, llm, server, orch, state


@pytest.fixture()
def sim(_booted):
    slack, drive, llm, server, orch, state = _booted
    simbot.search_api("/__sim/reset_rate_limits")
    simbot.search_api("/admin/clear_all")
    slack.reset(); drive.reset(); llm.reset()
    for f in state.iterdir():
        f.unlink()
    orch.event_storage.clear()
    orch.fetcher.list_gdrive_changes(setup=True)
    # standard cast: two members and one public channel the bot was added to
    slack.add_user("UALICE", "Alice Member")
    slack.add_user("UBOB", "Bob Member")
    slack.add_channel("CGEN", "general", members={"UALICE", "UBOB"})
    return Sim(slack, drive, llm, server, orch)


def pytest_runtest_logreport(report):
    """Write one evidence line per test (outcome + docstring) for the report."""
    if report.when != "call" and not (report.when == "setup" and report.outcome != "passed"):
        return
    OUT.mkdir(exist_ok=True)
    with open(OUT / "evidence.jsonl", "a") as f:
        f.write(json.dumps({"test": report.nodeid, "outcome": report.outcome,
                            "xfail_reason": getattr(report, "wasxfail", None),
                            "time": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
