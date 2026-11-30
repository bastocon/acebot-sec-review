# aCeBot: Security Review

| Item | Details |
|---|---|
| **Target** | aCeBot, the retrieval-augmented (RAG) Slack assistant of aCe |
| **Code basis** | `aisco_llm` (snapshot 2025-12-09), `aisco_llm_api` (snapshot 2025-11-10) |
| **Author** | S.H. |
| **Version** | Draft 1.2, 2026-01-20 |
| **Classification** | Public |

---

## 1. Summary

aCeBot answers questions from team members in Slack direct messages, using a search index built from the
team's Google Drive and from selected Slack channels. This review covers the bot and its search API. It
combines a threat model (STRIDE, OWASP Top 10 for LLM Applications 2025), a source code review, and dynamic
testing of the unmodified code in an isolated test environment (section 3).

The core controls work as intended. Slack requests are authenticated with HMAC signatures, ingestion is
limited to channels the bot has been added to, and the only write action (saving a summary to Drive) needs
explicit user confirmation. The significant risks sit in areas specific to RAG systems: the lifecycle of
indexed data, the trust placed in retrieved content, and resource limits.

| ID | Finding | Severity |
|---|---|---|
| F1 | Edits and Deletions Are Never Propagated to the Index | **High** |
| F2 | Retrieved Content Is Trusted; A Manipulated Answer Can Mislead, Phish and Persist | **Medium** |
| F3 | Untrusted Files Are Parsed Without Resource Limits | **Medium** |
| F4 | No Per-User Limits; One Member Can Exhaust the Service for Everyone | **Medium** |
| F5 | Search API: One Static, All-Powerful Token | Low |
| F6 | Message Roles Are Derived from Display Names | Low |

The most important finding is **F1**. Content that is edited or deleted at the source stays retrievable
indefinitely, including data that was removed deliberately. That makes deletion requests under the Swiss
Federal Act on Data Protection (FADP) impossible to fulfil. **F2** is analysed under the assumption that
prompt injection succeeds; the result is a bounded but real set of impact paths, the most relevant being
persistent poisoning of the shared knowledge base after a single user confirmation.

Seven further risks are known to aCe and controlled organisationally rather than technically (section
5). They are not counted as findings. Each comes with a low-cost technical guardrail.

All findings were reported and are **closed**.

---

## 2. System Overview

### 2.1 Architecture

<p align="center">
  <img src="assets/architecture.svg" alt="aCeBot architecture: Slack and Google Drive feed the bot; the bot and the search index run on one VM; the bot calls the language model" width="760">
</p>

*Figure 1. Green: user entry point. Blue: components operated by aCe; the dashed box is a single
host, on which the bot and the search index communicate over local HTTP. Grey: external services. The
dashed write path only runs after explicit user confirmation.*

| Component | Technology | Hosting |
|---|---|---|
| Bot server | Python, Flask (Slack Events API endpoint), APScheduler | Oracle Cloud VM, public URL for Slack events |
| Ingestion pipeline | Google Drive API v3, `slack_sdk`, PyPDF2, python-docx/-pptx, pandas, Tesseract OCR | Inside the bot server |
| Search API | FastAPI, SQLite FTS5 (BM25) + FAISS (`all-MiniLM-L6-v2`), hybrid ranking | Docker, same VM; called by the bot over local HTTP |
| Language model | `azure/gpt-4o` via OpenAI-compatible API | ETH-hosted gateway |

### 2.2 Data Flows

**Ingestion.** Two paths feed the index:

- *Google Drive (polling).* Every few seconds the bot calls `changes.list` with a stored page token. Changed
  files are downloaded or exported, converted to text (PDF, Office formats, ZIP, Google Docs), normalised and
  split into overlapping chunks.
- *Slack (event-based).* A new message in a channel the bot is a member of triggers an Events API callback.
  The bot fetches the thread and indexes it immediately. A periodic catch-up job picks up missed messages
  in public channels.

Chunks are sent to the search API (`/chunks/upsert`) together with metadata (document name, path, author
name, timestamps, link to the source).

**Retrieval and generation.** For a direct message, the bot sanitises and length-limits the query,
retrieves a few of the best-matching chunks via hybrid search, and sends a prompt to the model.
The prompt consists of the system prompt, the retrieved chunks (as a second `system` message), the thread
history and the query. The answer is posted as Slack `mrkdwn` together with buttons linking to the
source documents.

**Write-back.** The model has one tool, `want_to_save`. Calling it posts a Yes/No prompt in the user's
thread. On "Yes", the bot asks the model for a JSON summary of the thread and stores it as a text file in a dedicated Drive folder, where it is ingested like any other file.

### 2.3 Access Model

- Identity is provided by aCe's Google Workspace (single sign-on for Slack and Drive).
- Every member of the Slack workspace can query the bot. There are no guest accounts.
- The shared Drive contains no access-restricted folders; all content is intended for all members.
- The bot is added only to public channels, so ingested Slack content is readable by all members anyway.
- Retrieval carries no user identity. Access control therefore happens exclusively at ingestion time.

---

## 3. Scope, Assumptions and Methodology

### 3.1 Scope

| In scope | Out of scope |
|---|---|
| Bot: Slack request handling, ingestion (Drive, Slack), document parsing, prompt construction, tool handling, Drive write-back | Security of Slack, Google Workspace and Google Drive as platforms |
| Search API: authentication, endpoints, storage, deployment configuration | ETH model gateway and the model provider |
| Data lifecycle: indexing, updates, deletion, backups | Production hosts (operating system, network) |
| | Organisational identity management (see 3.2) |

### 3.2 Assumptions Resulting from the Scope

The following are treated as given. A failure here would affect aCe as a whole, not specifically
aCeBot, and belongs in a review of the organisation's IT.

- **Identity provider.** Google Workspace single sign-on is secure and accounts are not compromised. Account
  recovery, lost or reused passwords, missing multi-factor authentication and phishing of Google accounts
  are organisational issues and not assessed here.
- **Platforms.** Slack and Google APIs behave as documented, in particular Slack's request signing and the
  semantics of the Drive change feed.
- **Model provider.** The gateway and provider process data according to their terms and do not retain or
  expose prompts beyond that.
- **Code basis.** The provided snapshots are representative of production. Where they may not be, the
  finding says so (F1).

### 3.3 Methodology

1. **Threat model.** Data-flow diagram with trust boundaries, assets and attacker profiles; threats
   classified with STRIDE and mapped to the OWASP Top 10 for LLM Applications (2025).
2. **Code review.** Manual review of both repositories, with focus on the flows in
   section 2.2.
3. **Dynamic testing in a simulation.** Every finding marked "Test" was reproduced in a simulated
   environment. No real Slack workspace, Google account or language model was connected: the bot and the
   search API run unmodified, and the external services are replaced by local simulations.

| Element | Implementation |
|---|---|
| Bot and search API | Unmodified code, run locally on my machine; empty, disposable index |
| Slack | Simulated: local Slack Web API emulator, accessed through the official `slack_sdk` client; Events API callbacks signed with the v0 HMAC-SHA256 scheme |
| Google Drive | Simulated: in-process emulation of the Drive v3 client (`files.*`, `changes.*`), change-feed semantics as documented |
| Language model | Simulated: OpenAI-compatible stub that records prompts and returns scripted responses |
| Isolation | Production secrets excluded from the runtime copy; network guard rejecting all non-local connections |
| Observability | Unique canary strings in test content to trace data through ingestion, retrieval and prompts |

The suite contains 28 scenarios (Appendix A). Each finding is encoded as a test asserting the *secure*
behaviour and marked as an expected failure. A fix makes the test pass, after which it serves as a
regression test.

**Prompt injection.** The review does not measure how often a model follows injected instructions. That
depends on the provider and model version, which are dynamic and may change in the future. Instead it
assumes that an attacker can fully control one model response and tests what the surrounding system
permits. These properties are deterministic and owned by aCe.

### 3.4 Severity Rating

| Severity | Meaning |
|---|---|
| **High** | Exploitable by any member or occurring without an attacker; affects confidentiality, integrity or legal compliance of the whole corpus |
| **Medium** | Exploitable by any member with moderate effort, or by an external attacker with one precondition; impact on availability, integrity of answers, or a subset of data |
| **Low** | Limited impact or requires unlikely preconditions; defence-in-depth |

Ratings consider the actual user base: all members on Slack, no guest accounts.

---

## 4. Strengths

aCeBot was built with security in mind from the start, and several important controls are already in place
and work as intended. The following were confirmed during the review and form a solid base for the
recommendations in section 6.

| Control | Detail | Evidence |
|---|---|---|
| Slack request authentication | HMAC-SHA256 signature, short replay window, constant-time comparison; forged requests return 403 | Test |
| Ingestion limited by channel membership | Opt-in per channel: the bot only reads channels it has been explicitly added to; all others are not readable (`not_in_channel`) | Test |
| Human confirmation for writes | The model can only trigger a Yes/No prompt; target channel and thread are set by the backend, model-supplied arguments are ignored | Test |
| Limited reach of a manipulated answer | No retrieval tool for the model, no posting outside the user's DM, source buttons built from index metadata, DM answers not re-ingested | Test |
| Injection-safe storage queries | Parameterised SQL; FTS5 query terms sanitised | Code |
| Data minimisation | Author names indexed, e-mail addresses not | Code |

---

## 5. Organisational Controls and Accepted Risks

The following risks are known to aCe and controlled by agreement or process, not by code. They are
not findings. For each, the table states the consequence if the process fails once, and a guardrail that
would enforce it technically.

| ID | Control held by process | Failure mode | Technical guardrail |
|---|---|---|---|
| A1 | The bot is added only to public channels | If added to a private channel (or a channel later converted to private, or shared via Slack Connect), every member can retrieve its content through the bot. Reproduced in test. | Reject ingestion when `is_private`, `is_mpim` or `is_ext_shared`; notify when the bot joins a channel |
| A2 | The shared Drive contains no restricted content | A sensitive file stored there by mistake becomes searchable for all members; the bot makes it far easier to discover than browsing | Exclusion folder or label (e.g. `NoBot`) honoured by ingestion |
| A3 | Every Slack member is authorised | Accounts of former members remain active (known issue with high turnover) and keep full query access | Per-request check of `users.info` (`deleted`, `is_restricted`); Slack deactivation in the offboarding checklist |
| A4 | Credentials on developer machines, rotated manually | Former developers or lost devices retain access to Slack, Drive and the model API | Secrets on the server only; rotation on offboarding; service account in all modes |
| A5 | Index backups are taken manually | Backups retain deleted data without a defined retention period (cf. F1) | Defined retention and deletion of expired backups |
| A6 | Retrieved content is processed by an external model | Accepted for team-internal knowledge; relevant only if sensitive data enters the corpus (cf. A2) | Covered by A2 guardrail |
| A7 | Verbose logging of full Slack events is used in development only | If a development configuration runs in production, message texts and user IDs, including private DMs with the bot, end up in logs with weaker access control and longer retention | Gate payload logging behind a debug flag or log level that is off by default |

---

## 6. Findings

Each finding states severity, classification and evidence ("Test": reproduced in the test environment;
"Code": derived from code review). Code references point to the reviewed snapshot.

### F1: Edits and Deletions Are Never Propagated to the Index

| Severity | Classification | Component | Evidence | Status |
|---|---|---|---|---|
| **High** | OWASP LLM02, LLM08 · CWE-459 | Ingestion | Test (7 scenarios) | Closed |

**Description.** The index is append-only in practice. The ingestion function `chunk_and_send` skips every
document whose ID already exists in the index. Drive changes are requested with `includeRemoved=False`, and
trashed files are not detected. Slack `message_changed` events are discarded (the edited message carries an
`edited` key and is ignored in `handle_event`), and `message_deleted` and `channel_left` are not handled. The
client function `delete_by_document` exists but is never called.

| Event at the source | Effect on the index |
|---|---|
| Drive file edited | Old version remains; new version is never indexed |
| Drive file trashed or deleted | Remains |
| Slack message edited or deleted | Remains |
| New reply in an already indexed thread | Never indexed |
| Bot removed from a channel | Channel content remains |

**Impact.** Answers are based on outdated content without any indication. Content removed on purpose, such
as a credential pasted into a channel or personal data, remains retrievable by all members and persists in
every backup. Requests for erasure under the FADP (and the GDPR, where applicable) cannot be fulfilled.

**Recommendation.**

1. Replace instead of skip: on every change, delete the document's chunks (`delete_by_document`) and upsert
   the new version.
2. Request `includeRemoved=True` and evaluate `removed` and `trashed`; handle Slack `message_changed`,
   `message_deleted` and `channel_left`.
3. Add a periodic reconciliation job comparing index and sources.
4. Define a retention period for backups (A5).

*Note:* aCe recalls that updates were handled. This may apply to a newer version; the tests in
`test_02_lifecycle.py` verify it.

### F2: Retrieved Content Is Trusted; A Manipulated Answer Can Mislead, Phish and Persist

| Severity | Classification | Component | Evidence | Status |
|---|---|---|---|---|
| **Medium** | OWASP LLM01, LLM04, LLM05 · CWE-1427 | Prompt construction, output handling | Test (`test_04`–`test_06`) | Closed |

**Description.** `build_messages` places retrieved chunks in a `system`-role message, the position reserved
for the operator's instructions. Every member can edit the shared Drive and post in ingested channels, so
every member can place text in that position. Assuming the model follows such text (see 3.3), testing with
an attacker-controlled model response shows three impact paths:

| Path | Mechanism | Precondition |
|---|---|---|
| Misleading answer | Model output is posted verbatim as `mrkdwn`: arbitrary links with disguised labels (e.g. a link titled "Battery handbook" pointing to an external host), broadcast mentions. Genuine source buttons are rendered next to it. | None |
| Data exfiltration | The response can embed the system prompt, the retrieved chunks and the user's question in a URL | User clicks the link (zero-click via unfurling not tested) |
| Persistence | The response triggers `want_to_save`; after confirmation the model-authored summary is written to Drive, indexed with the next poll, and retrieved for other users | User clicks "Yes" |

A full analysis with all paths is in `03-injection-impact-paths.md`.

**Impact.** Integrity of answers for any user whose question retrieves the manipulated chunk; credential
phishing with links that appear to originate from the bot; persistent poisoning of the shared corpus after a
single confirmation.

**Recommendation.**

1. Treat model output as untrusted: allow-list link targets (Drive, Slack, aCe domains), neutralise
   `<!channel>`, `<!here>` and user mentions, set `unfurl_links` and `unfurl_media` to `false`.
2. Pass retrieved content as a delimited `user` message, not as `system`.
3. Mark saved summaries as bot-generated in their metadata and display the full summary before confirmation.
   Summaries stay indexed, since otherwise the knowledge is lost, but are labelled as bot-generated when
   retrieved.
4. Injection classifiers may be added, but are not a substitute for 1–3.

### F3: Untrusted Files Are Parsed Without Resource Limits

| Severity | Classification | Component | Evidence | Status |
|---|---|---|---|---|
| **Medium** | CWE-409, CWE-400 · OWASP LLM10 | Ingestion (`preprocess_utils`) | Code | Closed |

**Description.** Every file in the shared Drive is downloaded and parsed in the bot process. ZIP archives are
unpacked with `zipfile.extractall` without limits on uncompressed size, file count or compression ratio.
Parsers (PyPDF2, python-docx, python-pptx, Tesseract) run without timeouts.

**Impact.** A single file, deliberately crafted (compression bomb, malformed PDF) or simply large, can
exhaust disk or memory and stop ingestion or the entire bot, including question answering.

**Recommendation.**

1. Enforce limits on archive size, entry count and uncompressed size.
2. Apply timeouts to parsing.
3. Run parsing in a separate worker process.

### F4: No Per-User Limits; One Member Can Exhaust the Service for Everyone

| Severity | Classification | Component | Evidence | Status |
|---|---|---|---|---|
| **Medium** | OWASP LLM10 · CWE-770 | Bot, search API | Test (3 scenarios) | Closed |

**Description.** The bot enforces no per-user rate limit, and model calls have no `max_tokens`. The only
limits are in the search API and are keyed per token and endpoint, so they apply to the bot as a whole and
allow only a few dozen searches and uploads per minute.

- A burst of questions from one member exhausts the search limit; the next user's question is
  answered without any retrieved context (search fails with 429, the error is swallowed).
- A burst of messages in an ingested channel exhausts the upload limit; a Drive document changed in that window fails
  to upload. The error is swallowed and the change feed has advanced, so the document is never retried.

**Impact.** Any single account can degrade answers for all users, cause permanent gaps in the index, and
generate unbounded model costs.

**Recommendation.**

1. Per-user limits in the bot (rate and daily quota).
2. `max_tokens` on model calls and a budget alert at the provider.
3. A retry queue for failed upserts.
4. Separate limits for bot traffic and admin operations.

### F5: Search API: One Static, All-Powerful Token

| Severity | Classification | Component | Evidence | Status |
|---|---|---|---|---|
| **Low** | CWE-284, CWE-250 | Search API, deployment | Code | Closed |

**Description.** The bot and the search API run on the same VM and communicate over local HTTP, so the API
does not need to be reachable from outside. `docker-compose.yaml` nevertheless publishes port 8000 on all
interfaces; external access is prevented only by the VM firewall. All endpoints, including
`/admin/clear_all` and `/chunks/delete_by_document`, accept the same static `X-Token`; bot operations and
administrative operations are not separated. Uvicorn runs with `--reload` and the container runs as root.

**Impact.** Exposure depends on a single network control: a firewall change, a migration to another host or
a second network interface would make the API reachable without any change to the application. Behind the
firewall, the token is the remaining barrier, and it is long-lived and stored on developer machines (A4).
Whoever can reach the port and holds the token has full read, write and delete access to the corpus. Write
access enables the poisoning described in F2 without any user interaction.

**Recommendation.**

1. Bind the API to the loopback interface (`127.0.0.1:8000:8000`) so it is not exposed even without the
   firewall.
2. Separate a read/upsert token for the bot from an admin token, or disable admin endpoints in production.
3. Run the container as an unprivileged user without `--reload`.

### F6: Message Roles Are Derived from Display Names

| Severity | Classification | Component | Evidence | Status |
|---|---|---|---|---|
| Low | OWASP LLM01 · CWE-290 | Prompt construction | Test | Closed |

**Description.** `build_messages` assigns the `assistant` role to history entries whose sender name matches
a fixed set (`aCeBot`, `acebot`, `bot`, …). A member with that display name is presented to the model as the
bot.

**Impact.** Fabricated "previous answers" increase the credibility of manipulated context (F2).

**Recommendation.** Determine roles from `bot_id` or the bot's user ID.

---

## 7. Overview

The table below summarises all six findings with their severity, evidence and status.

| ID | Finding | Severity | Evidence | Status |
|---|---|---|---|---|
| F1 | Edits and Deletions Are Never Propagated to the Index | High | Test | Closed |
| F2 | Retrieved Content Is Trusted; A Manipulated Answer Can Mislead, Phish and Persist | Medium | Test | Closed |
| F3 | Untrusted Files Are Parsed Without Resource Limits | Medium | Code | Closed |
| F4 | No Per-User Limits; One Member Can Exhaust the Service for Everyone | Medium | Test | Closed |
| F5 | Search API: One Static, All-Powerful Token | Low | Code | Closed |
| F6 | Message Roles Are Derived from Display Names | Low | Test | Closed |

---

## 8. Lessons Learned

At the time of this review, I led the team that built aCeBot. Several findings trace back to early design
decisions I was part of, made to get a working system into the team's hands quickly. Looking at them again
from an attacker's perspective was one of the most valuable parts of this work, and the lessons below now
shape how I approach new designs.

**Designed for adding, not for forgetting.** Ingestion was built around the question "what is new?".
Skipping existing documents was a cheap way to avoid duplicates, and deletion was treated as an edge case.
In a system that copies other people's data, deletion is a core requirement and belongs in the first
version.

**Trusted our own corpus.** Because the content came from our own team, we gave it the most trusted position
in the prompt. Retrieved text should be handled like user input, and model output like untrusted output that
is validated before it reaches Slack.

**Access control by convention.** "Only add the bot to public channels" worked because a few people knew the
rule. A single check in the ingestion code would make it independent of who is on the team in a given
semester.

**Limits in the wrong place.** The search API counts requests per token. That protects the server, not the
users from each other. Limits belong where users are distinguishable: in the bot, per member.

**Prototype settings in production.** A single token, a port published on all interfaces and development settings were reasonable
for a first working version. The missing step was hardening the service once it held real data.

---

## Appendix A: Test Suite

Location: [`sim/`](sim/) (setup in [`sim/README.md`](sim/README.md)).

| Area | File | Scenarios |
|---|---|---|
| Baseline operation and existing controls | [`test_01_baseline.py`](sim/harness/tests/test_01_baseline.py) | 3 |
| Data lifecycle (F1) | [`test_02_lifecycle.py`](sim/harness/tests/test_02_lifecycle.py) | 7 |
| Access and channel opt-in (A1) | [`test_03_access.py`](sim/harness/tests/test_03_access.py) | 2 |
| Prompt construction (F2, F6) | [`test_04_prompt.py`](sim/harness/tests/test_04_prompt.py) | 3 |
| Save flow (F2) | [`test_05_save_flow.py`](sim/harness/tests/test_05_save_flow.py) | 2 |
| Attacker-controlled response (F2) | [`test_06_compromised_model.py`](sim/harness/tests/test_06_compromised_model.py) | 8 |
| Resource consumption (F4) | [`test_07_consumption.py`](sim/harness/tests/test_07_consumption.py) | 3 |

Result on the reviewed snapshot: 15 passed, 13 expected failures (12 findings, 1 demonstrated organisational
control).
