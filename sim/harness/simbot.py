"""Boots the real aCeBot code (sanitised copy in sim/runtime/bot) against the fakes.

What is replaced, and how:
  - Slack:   `WebClient` in chatbot.fetch.api is pointed at FakeSlack (real slack_sdk, real HTTP).
  - Drive:   `Fetch.authenticate('gdrive')` installs FakeDrive; MediaIoBase{Down,Up}load are faked.
  - LLM:     API_BASE_URL points at FakeLLM (real openai client, real HTTP).
  - Search:  the real search API on 127.0.0.1:8000 (empty throwaway DB).
  - Slack -> bot events: signed exactly like Slack does (v0 HMAC-SHA256), posted to the real Flask app.
Nothing in the bot's logic is modified. Unused heavy chunking strategies are stubbed (never called).
"""
import hashlib
import hmac
import json
import os
import socket
import sys
import time
import types
import urllib.parse
from functools import partial
from pathlib import Path

SIM = Path(__file__).resolve().parent.parent
RUNTIME_BOT = SIM / "runtime" / "bot"
SIGNING_SECRET = "sim-signing-secret"
SEARCH_URL = "http://127.0.0.1:8000"
SEARCH_TOKEN = "sim-search-token"


# --------------------------------------------------------------------------- safety: no egress
def install_network_guard():
    """Refuse any outbound connection that is not to localhost (replaces Docker's internal network)."""
    allowed = {"127.0.0.1", "localhost", "::1"}
    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if isinstance(host, str) and host not in allowed and not host.startswith("/"):
            raise PermissionError(f"[sim network guard] blocked outbound connection to {address}")
        return real_connect(self, address)

    socket.socket.connect = guarded


def _stub_heavy_strategies():
    for name, cls in (("semantic", "SemanticSplitter"), ("late", "LateSplitter")):
        mod = types.ModuleType(f"chatbot.chunking.strategies.{name}")
        setattr(mod, cls, type(cls, (), {"chunk": lambda self, doc: (_ for _ in ()).throw(
            RuntimeError(f"{cls} stubbed in simulation"))}))
        sys.modules[mod.__name__] = mod


def boot(fake_slack, fake_drive, fake_llm, state_dir: Path):
    """Import and construct the real Orchestrator + Flask app. Returns (server_module, orchestrator)."""
    if not RUNTIME_BOT.exists():
        raise RuntimeError("run `python prepare.py` first")
    assert not (RUNTIME_BOT / "chatbot" / ".env").exists(), "real .env must never be in the runtime copy"

    os.environ.update({
        "SLACK_BOT_TOKEN": "xoxb-sim", "SLACK_SIGNING_SECRET": SIGNING_SECRET,
        "OPENAI_API_KEY": "sk-sim", "API_BASE_URL": fake_llm.base_url,
        "OCI_PUBLIC_IP": SEARCH_URL, "SEARCH_API_TOKEN": SEARCH_TOKEN,
        "GOOGLE_DRIVE_CREDENTIALS_JSON": json.dumps({"installed": {"client_id": "sim"}}),
    })
    sys.path.insert(0, str(RUNTIME_BOT))
    _stub_heavy_strategies()

    import chatbot.fetch.api as fapi
    from fakes.drive import FakeMediaIoBaseDownload, FakeMediaIoBaseUpload

    # State files (page token, Slack timestamps) go to a per-run directory.
    fapi.ENV_PATH = str(state_dir)
    # Slack: real slack_sdk client, pointed at the fake server.
    fapi.WebClient = partial(fapi.WebClient, base_url=fake_slack.base_url)
    # Drive: fake service + media helpers.
    fapi.MediaIoBaseDownload = FakeMediaIoBaseDownload
    fapi.MediaIoBaseUpload = FakeMediaIoBaseUpload
    real_auth = fapi.Fetch.authenticate

    def authenticate(self, source, slack_token=None):
        if source == "gdrive":
            self._service_gdrive = fake_drive
            return
        return real_auth(self, source, slack_token)

    fapi.Fetch.authenticate = authenticate

    import chatbot.server as server
    from chatbot.orchestrator.orchestrator import Orchestrator
    orch = Orchestrator()
    server.orch = orch            # server.py only creates `orch` under __main__
    orch.fetcher.list_gdrive_changes(setup=True)   # same as server startup
    return server, orch


# --------------------------------------------------------------------------- Slack -> bot
def _sign(body: bytes, ts: str = None):
    ts = ts or str(int(time.time()))
    base = b"v0:" + ts.encode() + b":" + body
    sig = "v0=" + hmac.new(SIGNING_SECRET.encode(), base, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig}


_event_counter = [0]


def send_event(client, event: dict, *, signed=True):
    """POST an Events API callback exactly like Slack would."""
    _event_counter[0] += 1
    payload = {"type": "event_callback", "team_id": "TSIM", "api_app_id": "ASIM",
               "event_id": f"Ev{_event_counter[0]:06d}", "event_time": int(time.time()), "event": event}
    body = json.dumps(payload).encode()
    headers = _sign(body) if signed else {"X-Slack-Request-Timestamp": str(int(time.time())),
                                          "X-Slack-Signature": "v0=" + "0" * 64}
    return client.post("/slack/events", data=body, headers={**headers, "Content-Type": "application/json"})


def send_interaction(client, payload: dict):
    body = urllib.parse.urlencode({"payload": json.dumps(payload)}).encode()
    return client.post("/slack/interactivity", data=body,
                       headers={**_sign(body), "Content-Type": "application/x-www-form-urlencoded"})


# --------------------------------------------------------------------------- search API helpers
def search_api(path, payload=None, method="POST"):
    import requests
    r = requests.request(method, SEARCH_URL + path, headers={"X-Token": SEARCH_TOKEN}, json=payload, timeout=60)
    r.raise_for_status()
    return r.json()


def index_contains(text: str) -> bool:
    """True if any indexed chunk contains `text` (the bot lowercases content, so compare lowercase)."""
    hits = search_api("/search", {"query": text, "top_k": 50})
    return any(text.lower() in h["chunk"]["content"].lower() for h in hits)


class PreconditionFailed(RuntimeError):
    """Setup step did not work; must not be mistaken for a confirmed finding (xfail only catches AssertionError)."""


def require(cond, what):
    if not cond:
        raise PreconditionFailed(what)
