# aCeBot simulation

Runs the **real** aCeBot code (bot + search API) against fakes of Slack, Google Drive and the LLM.
No Slack workspace, no Google account, no production access needed.

| Part | Real or fake | How |
|---|---|---|
| Bot logic (`aisco_llm/src`) | real, unmodified | sanitised copy in `runtime/bot` (no `.env`, tokens or state files) |
| Search API (`aisco_llm_api`) | real, unmodified | sanitised copy in `runtime/api`, empty throwaway DB, `api/shim.py` adapter* |
| Slack Web API | fake (`harness/fakes/slack_api.py`) | real `slack_sdk` client talking HTTP to a local server |
| Slack → bot events | simulated | signed with Slack's v0 HMAC scheme, posted to the real Flask endpoints |
| Google Drive | fake (`harness/fakes/drive.py`) | in-process client surface: `files.*`, `changes.*`, change feed semantics per Drive docs |
| LLM | fake (`harness/fakes/llm.py`) | OpenAI-compatible endpoint; records prompts, deterministic replies |

\* The bot snapshot calls `/collections/<name>/…`; the API snapshot serves the same routes without the
prefix (different versions). The shim strips the prefix. It also offers `/__sim/reset_rate_limits` for the
test suite. Neither is a finding.

**Safety:** the harness never loads the real `.env` (`prepare.py` refuses to copy it), sets fake
credentials, and installs a network guard that blocks every non-localhost connection. Nothing can reach
real Slack, Google or the LLM, even by accident.

## Run

```bash
cd sim
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt   # once
.venv/bin/python prepare.py          # refresh sanitised copies after code changes
./run_api.sh &                       # search API on 127.0.0.1:8000
.venv/bin/python -m pytest -rxX      # scenarios; evidence lines go to out/evidence.jsonl
```

## How to read the results

- `passed`: positive controls and observations (e.g. signature check works, opt-in works).
- `xfailed`: **confirmed finding** (F) or demonstrated consequence of a process-held assumption (A, reason starts with `ASSUMPTION`). The test asserts the secure behaviour and is marked
  `xfail(strict=True, raises=AssertionError)`. Setup problems raise `PreconditionFailed`, so they can never be
  mistaken for a finding.
- `XPASS` (= failure): the behaviour was fixed. Remove the marker; the test is now a regression test.

## Limits

- No real model is used on purpose. Prompt injection is treated as *possible* (provider behaviour is unknown and
  changes); `test_06_compromised_model.py` scripts the fake LLM as a fully attacker-controlled model and tests
  what the surrounding system lets through. See finding F2 in the [report](../README.md).
- Slack rendering (mrkdwn, link unfurling) and real event delivery/scopes need a real workspace.
- Drive's change feed is modelled from the API docs, not recorded from the real drive.
