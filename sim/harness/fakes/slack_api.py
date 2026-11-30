"""Minimal fake of the Slack Web API, served over HTTP so the real slack_sdk WebClient talks to it.

Implements only the methods aCeBot uses. Every call is recorded in `calls` for assertions.
Behaviour that matters for the review is modelled after Slack's documented semantics:
  - conversations.history / .replies return `not_in_channel` if the bot is not a member
  - conversations.list(types="public_channel") returns public channels only
"""
import itertools
import json
import threading
import time

from flask import Flask, request, jsonify
from werkzeug.serving import make_server

BOT_USER_ID = "UBOT"


class FakeSlack:
    def __init__(self, port: int = 9001):
        self.port = port
        self.base_url = f"http://127.0.0.1:{port}/api/"
        self._ts = itertools.count(1)
        self.lock = threading.Lock()
        self.reset()
        self.app = self._build_app()
        self._server = None

    # ------------------------------------------------------------------ state
    def reset(self):
        self.users = {BOT_USER_ID: {"id": BOT_USER_ID, "real_name": "aCeBot", "is_bot": True}}
        self.channels = {}   # id -> {id, name, is_im, is_private, members:set}
        self.messages = {}   # channel -> [msg]
        self.calls = []      # (method, params)

    def next_ts(self) -> str:
        # strictly increasing, realistic-looking Slack timestamps
        return f"{int(time.time())}.{next(self._ts):06d}"

    def add_user(self, uid, real_name):
        self.users[uid] = {"id": uid, "real_name": real_name, "is_bot": False}

    def add_channel(self, cid, name, members, private=False, bot_member=True):
        members = set(members) | ({BOT_USER_ID} if bot_member else set())
        self.channels[cid] = {"id": cid, "name": name, "is_im": False,
                              "is_private": private, "members": members}
        self.messages.setdefault(cid, [])

    def add_im(self, cid, user):
        self.channels[cid] = {"id": cid, "is_im": True, "is_private": True,
                              "members": {user, BOT_USER_ID}, "user": user}
        self.messages.setdefault(cid, [])

    def post(self, channel, user, text, thread_ts=None, **extra):
        """A human posts a message (state only; the caller sends the matching event)."""
        ts = self.next_ts()
        msg = {"type": "message", "user": user, "text": text, "ts": ts, **extra}
        if thread_ts:
            msg["thread_ts"] = thread_ts
        with self.lock:
            self.messages[channel].append(msg)
        return msg

    def edit(self, channel, ts, new_text):
        for m in self.messages[channel]:
            if m["ts"] == ts:
                m["text"] = new_text
                m["edited"] = {"user": m.get("user"), "ts": self.next_ts()}
                return m
        raise KeyError(ts)

    def delete(self, channel, ts):
        before = len(self.messages[channel])
        self.messages[channel] = [m for m in self.messages[channel] if m["ts"] != ts]
        assert len(self.messages[channel]) == before - 1

    def bot_posts(self, channel=None):
        return [p for (m, p) in self.calls if m == "chat.postMessage"
                and (channel is None or p.get("channel") == channel)]

    # ------------------------------------------------------------------ http
    def _build_app(self):
        app = Flask("fake-slack")

        @app.post("/api/<method>")
        def api(method):
            params = dict(request.form.items())
            if request.is_json:
                params.update(request.get_json(silent=True) or {})
            params.update(request.args.items())
            for k in ("blocks",):
                if isinstance(params.get(k), str):
                    try:
                        params[k] = json.loads(params[k])
                    except ValueError:
                        pass
            self.calls.append((method, params))
            handler = getattr(self, "m_" + method.replace(".", "_"), None)
            if handler is None:
                return jsonify({"ok": False, "error": "unknown_method"})
            return jsonify(handler(params))

        return app

    def _not_member(self, cid):
        ch = self.channels.get(cid)
        if ch is None:
            return {"ok": False, "error": "channel_not_found"}
        if BOT_USER_ID not in ch["members"]:
            return {"ok": False, "error": "not_in_channel"}
        return None

    # ------------------------------------------------------------------ methods
    def m_auth_test(self, p):
        return {"ok": True, "user_id": BOT_USER_ID, "user": "acebot", "team": "sim"}

    def m_users_info(self, p):
        u = self.users.get(p.get("user"))
        return {"ok": True, "user": u} if u else {"ok": False, "error": "user_not_found"}

    def m_users_list(self, p):
        return {"ok": True, "members": list(self.users.values())}

    def m_conversations_info(self, p):
        ch = self.channels.get(p.get("channel"))
        if not ch:
            return {"ok": False, "error": "channel_not_found"}
        out = {k: v for k, v in ch.items() if k != "members"}
        return {"ok": True, "channel": out}

    def m_conversations_list(self, p):
        types = (p.get("types") or "public_channel").split(",")
        res = []
        for ch in self.channels.values():
            kind = "im" if ch["is_im"] else ("private_channel" if ch["is_private"] else "public_channel")
            if kind in types:
                res.append({k: v for k, v in ch.items() if k != "members"})
        return {"ok": True, "channels": res}

    def m_conversations_history(self, p):
        err = self._not_member(p.get("channel"))
        if err:
            return err
        oldest = float(p.get("oldest", 0) or 0)
        top = [m for m in self.messages[p["channel"]]
               if "thread_ts" not in m or m["thread_ts"] == m["ts"]]
        return {"ok": True, "messages": [m for m in reversed(top) if float(m["ts"]) > oldest]}

    def m_conversations_replies(self, p):
        err = self._not_member(p.get("channel"))
        if err:
            return err
        ts = p.get("ts")
        msgs = [m for m in self.messages[p["channel"]]
                if m["ts"] == ts or m.get("thread_ts") == ts]
        return {"ok": True, "messages": msgs}

    def m_chat_postMessage(self, p):
        ts = self.next_ts()
        msg = {"type": "message", "user": BOT_USER_ID, "bot_id": "BSIM", "text": p.get("text", ""),
               "ts": ts, "blocks": p.get("blocks")}
        if p.get("thread_ts"):
            msg["thread_ts"] = p["thread_ts"]
        with self.lock:
            self.messages.setdefault(p["channel"], []).append(msg)
        return {"ok": True, "channel": p["channel"], "ts": ts, "message": msg}

    def m_chat_update(self, p):
        return {"ok": True, "channel": p.get("channel"), "ts": p.get("ts")}

    def m_reactions_add(self, p):
        return {"ok": True}

    def m_reactions_remove(self, p):
        return {"ok": True}

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        self._server = make_server("127.0.0.1", self.port, self.app, threaded=True)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self._server:
            self._server.shutdown()
