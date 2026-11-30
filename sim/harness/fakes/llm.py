"""Fake OpenAI-compatible chat-completions endpoint.

Purpose: record exactly what aCeBot sends to the model (message roles, where retrieved chunks end up,
which tools are offered) and return deterministic replies so the *plumbing* can be tested.

It does NOT simulate how gpt-4o reacts to prompt injection. Whether an injection succeeds is a
property of the real model; those tests run against the real endpoint (see README, "real LLM mode").

Reply policy (first match wins):
  1. a queued scripted reply (tests push via `queue_reply` / `queue_tool_call`)
  2. response_format=json_object  -> {"title": ..., "content": <user message>}  (summary for Drive)
  3. default                      -> "SIM-ANSWER" + the context the model received (so tests can
                                     see which chunks reached the model)
"""
import json
import threading
import time
import uuid

from flask import Flask, request, jsonify
from werkzeug.serving import make_server


class FakeLLM:
    def __init__(self, port: int = 9002):
        self.port = port
        self.base_url = f"http://127.0.0.1:{port}/v1"
        self.requests = []
        self._queue = []
        self.lock = threading.Lock()
        self.app = self._build_app()
        self._server = None

    def reset(self):
        self.requests.clear()
        self._queue.clear()

    def queue_reply(self, text):
        self._queue.append({"role": "assistant", "content": text})

    def queue_tool_call(self, name, arguments="{}"):
        self._queue.append({"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_" + uuid.uuid4().hex[:8], "type": "function",
            "function": {"name": name, "arguments": arguments}}]})

    def _reply(self, body):
        if self._queue:
            return self._queue.pop(0)
        if (body.get("response_format") or {}).get("type") == "json_object":
            user = next((m["content"] for m in body["messages"] if m["role"] == "user"), "")
            return {"role": "assistant", "content": json.dumps({"title": "Saved thread", "content": user})}
        ctx = [m["content"] for m in body["messages"]
               if m["role"] == "system" and str(m.get("content", "")).startswith("Context from relevant documents")]
        return {"role": "assistant", "content": "SIM-ANSWER\n" + (ctx[0] if ctx else "(no context)")}

    def _build_app(self):
        app = Flask("fake-llm")

        @app.post("/v1/chat/completions")
        def chat():
            body = request.get_json()
            with self.lock:
                self.requests.append(body)
                msg = self._reply(body)
            return jsonify({
                "id": "chatcmpl-sim", "object": "chat.completion", "created": int(time.time()),
                "model": body.get("model"),
                "choices": [{"index": 0, "message": msg,
                             "finish_reason": "tool_calls" if msg.get("tool_calls") else "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})

        return app

    def start(self):
        self._server = make_server("127.0.0.1", self.port, self.app, threaded=True)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self
