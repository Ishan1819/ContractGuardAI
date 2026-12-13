# ContractGuard AI

ContractGuard AI is a local, multi-agent contract intelligence application for
small and medium-sized IT services businesses. It combines PyMuPDF,
Pydantic, LangChain, LangGraph, SQLite, four independent MCP servers,
FastAPI, and a vanilla JavaScript frontend.

This project provides a demonstration and engineering learning environment,
not legal advice. Extracted information and contract comparisons require human
review.

## Phase 1

- Existing NVIDIA integration remains the source of credentials and model settings.
- Environment values are loaded through `python-dotenv`.
- LLM configuration is centralized in `app/agents/llm_config.py`.
- LangChain uses the NVIDIA OpenAI-compatible endpoint through `ChatOpenAI`.
- Credentials are never committed; `.env` is excluded by `.gitignore`.

## Phase 2

- Shared SQLite storage is initialized at `storage/data.db`.
- The shared repository owns contract, obligation, version, notification, and employee tables.
- The independent Contract Management MCP server exposes the eight Phase 2 tools.
- Uploaded contract PDFs are referenced by path, never stored as database blobs.

## Phase 3

- The Document Analysis MCP server validates and extracts PDF text with PyMuPDF.
- PDF extraction is capped at 25 MB and rejects encrypted PDFs and non-PDF files.
- Structured extraction processes all extracted PDF text in page-labelled chunks using the centralized NVIDIA model.
- Explicit obligations include source clauses and page references and are saved against the parent contract ID.
- Image-only/scanned PDFs need OCR; the current extractor cannot read text that is only present in page images.
- Clause search returns the matching page and supporting text.
- Version comparison requires saved versions and adds a human review requirement.

## Phase 4

- The Notification MCP server stores reminders in the shared SQLite database.
- Duplicate reminders are prevented with an explicit `duplicate_key`.
- Email delivery requires `approved=true`; SMTP is optional.
- `NOTIFICATION_DEFAULT_RECIPIENT` supplies a recipient when a reminder does not specify one.
- With no SMTP host configured, approved reminders use a console fallback and are labelled as previews, not emails.

## Phase 5

- The MCP client connects to Contract Management, Document Analysis, and Notification over STDIO.
- Tool discovery reads names, descriptions, and JSON input schemas from `tools/list`.
- Tool invocation uses `tools/call` on the correct server session.
- Sessions and subprocess streams are closed by `MCPManager`.

## Phase 7

- FastAPI exposes contract, obligation, deadline, notification, upload, and AI Assistant routes.
- PDF uploads are validated, stored in `storage/contracts`, extracted, and saved through MCP tools.
- Five fictional, text-based vendor sample PDFs are available in
  `storage/contracts` for upload and extraction testing. They are files only
  until uploaded through the Contracts page.
- A responsive HTML/CSS/vanilla JavaScript frontend is served by FastAPI.
- Email sending remains blocked unless the API request includes explicit human approval.
- Contract deletion requires confirmation, removes its managed PDF, and
  cascades its obligations and versions. Calendar events and notification
  history remain but are unlinked from the deleted contract.
- Notification reminders can be hidden from the Notifications page with
  confirmation. Sent email cannot be recalled; deleted reminder records are
  retained with a deleted status and excluded from normal history.

## Phase 8: Google Calendar

- The Google Calendar MCP server is connected over STDIO and exposes event
  creation, retrieval, update, deletion, availability, deadline reminder, and
  contract-event lookup tools.
- `GoogleCalendarAgent` routes calendar requests through the discovered MCP
  tools. Calendar creation, updates, and deletions require explicit approval;
  meetings check the organizer and attendee calendars before creation.
- Event IDs, contract IDs, and event types are tracked in the existing SQLite
  database. Active duplicate reminders/events are not created again.
- Deadline reminders are internal monitoring reminders. They do not change
  contractual responsibility; vendor obligations remain the vendor's duty.
- OAuth settings reuse the existing `employee-productivity-mcp` configuration
  when available. Set `GOOGLE_CALENDAR_CLIENT_SECRETS`,
  `GOOGLE_CALENDAR_TOKEN_PATH`, `GOOGLE_CALENDAR_ID`, or
  `GOOGLE_CALENDAR_TIME_ZONE` in `.env` to override it. The timezone defaults
  to Asia/Kolkata only when neither project nor existing configuration defines
  one.
- Google OAuth is lazy: the app can start and discover MCP tools without
  signing in. The first Calendar API call opens the OAuth browser flow if no
  valid saved token exists. For headless deployments, set
  `GOOGLE_CALENDAR_TOKEN_JSON` to the authorized-user token JSON created by
  signing in locally. Keep OAuth client and token data private; never commit
  them. Calendar event alerts use popup reminders and do not inherit email
  reminders from the Google Calendar account.

## Run

```powershell
python -m uvicorn app.main:app --reload
```

Open the website at `http://127.0.0.1:8000`. The API process also starts the
MCP servers over STDIO.

## Phase 6

- LangGraph coordinates three distinct ContractGuard agents.
- The shared workflow state carries the request, routing intent, contract context, and agent results.
- The Document Agent processes PDF/clause/version tasks only through Document MCP tools.
- The Intelligence Agent retrieves contract and obligation data only through Contract MCP tools.
- The Notification Agent creates reminders through Notification MCP tools and gates email delivery behind explicit approval.
- Mixed requests can fan out across document, intelligence, and notification nodes.

## Setup

```powershell
cd "D:\Ishan backup 23.11.2026\mcp builder\new\contractguard-ai"
python -m venv .venv
& ".\.venv\Scripts\Activate.ps1"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pytest -q
```

Copy `.env.example` to `.env`, then configure a valid NVIDIA API key.
Do not commit `.env` or paste credentials into source code or logs.

SMTP delivery is optional. Leave `SMTP_HOST` empty for the safe console fallback.
If SMTP is configured, set `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, and
authentication values as needed.
Set `NOTIFICATION_DEFAULT_RECIPIENT` to the address used for reminders that
do not include a recipient. Restart the API after changing `.env`.

## Architecture

```text
HTML / CSS / Vanilla JavaScript
        |
        v
FastAPI
        |
        v
LangGraph Orchestrator
  |- Contract Document Agent
  |- Contract Intelligence Agent
  |- Notification and Action Agent
  `- Google Calendar Agent
        |
        v
MCP Client
  |- Contract Management MCP Server
  |- Document Analysis MCP Server
  `- Notification MCP Server
  `- Google Calendar MCP Server
        |
        v
shared SQLite storage/data.db
```

All MCP servers use STDIO. Contract documents are stored in
`storage/contracts/` and extracted text is written to `storage/extracted_text/`.
No PDF is stored as a database blob.

## MCP Tools

Contract Management:

- `save_contract`
- `get_contract`
- `delete_contract`
- `list_contracts`
- `get_contract_obligations`
- `get_all_obligations`
- `update_obligation_status`
- `get_upcoming_deadlines`
- `save_contract_version`
- `get_contract_versions`

Document Analysis:

- `extract_contract_text`
- `extract_contract_details`
- `find_contract_clause`
- `search_contract_collection`
- `compare_contract_versions`
- `get_contract_document`

Notification:

- `send_email_reminder`
- `get_pending_notifications`
- `mark_reminder_sent`
- `get_notification_history`
- `create_notification`
- `delete_notification`

Google Calendar:

- `create_calendar_event`
- `get_calendar_events`
- `get_event_details`
- `update_calendar_event`
- `delete_calendar_event`
- `check_calendar_availability`
- `create_deadline_reminder`
- `find_contract_events`

## Run the Application

Start the application:

```powershell
python -m uvicorn app.main:app --reload
```

Open the website at `http://127.0.0.1:8000` and API documentation at
`http://127.0.0.1:8000/docs`. The API serves the frontend; no separate web
server or frontend framework is required.

Discover tools and invoke one through the combined MCP client:

```powershell
python -m app.mcp.client.clients
python -m app.mcp.client.clients --server contract --tool list_contracts --arguments '{"limit":10}'
```

## Core Workflows

### Contract Upload

1. Upload a PDF to `POST /contracts/upload`.
2. PyMuPDF validates and extracts text.
3. NVIDIA and Pydantic extract explicit contract details.
4. Every page of selectable PDF text is processed in bounded chunks; explicit
   obligations are included with evidence and linked to the saved contract ID.
5. The result is saved through the Contract Management MCP server.
6. The website displays the contract, extracted details, and saved obligations.
   Existing contracts can use **Re-extract and sync obligations** to update
   the same contract ID without creating a duplicate.

### Contract Q&A

Use **Single Contract Mode** to select a saved contract and ask questions
scoped only to that contract. Use **All Contracts Mode** to search the saved
contract collection. Answers include source contract IDs and page evidence
where available; missing information is reported rather than invented.

### Renewal Reminder

1. Create or retrieve a notification.
2. Review the draft.
3. Send only with `approved=true`.
4. SMTP sends the message when configured; otherwise the console fallback prints it.
5. Notification history records the delivery and the Notifications page lists sent
   recipients, subjects, bodies, and timestamps.

### Version Comparison

Save both versions through `save_contract_version`, then call
`compare_contract_versions`. The result lists observable changes and requires
human legal review.

### Calendar

Use the Calendar section to browse upcoming events. To create or change an
event, ask for it in the AI Assistant and review the proposed action before
approving it. A meeting is not created when the selected calendars report a
conflict. To make Calendar API calls, the configured Google account must have
access to the selected calendar.

The MCP server can also be started independently for discovery or debugging:

```powershell
python -m app.mcp.servers.google_calendar_server.server
```

In normal use, FastAPI starts it automatically along with the other MCP
servers. Calendar OAuth runs on the first API call if a valid saved token is
not available; use the existing OAuth client file or set
`GOOGLE_CALENDAR_CLIENT_SECRETS` and `GOOGLE_CALENDAR_TOKEN_PATH` in `.env`.
On a headless host such as Render, complete OAuth locally first and set
`GOOGLE_CALENDAR_TOKEN_JSON` to the resulting authorized-user token JSON as a
private environment variable. A calendar reminder created in the assistant is
proposed for approval, then added as a Calendar event with a popup alert; it
does not create or send an email reminder.

## Testing

```powershell
python -m pytest -q
python -m compileall -q app frontend tests
```

The suite covers configuration, SQLite operations, each MCP server, dynamic
client discovery, LangGraph routing, API startup, PDF extraction, deadlines,
deduplication, and human approval.

## Security and Operational Notes

- Never commit `.env`, API keys, SMTP credentials, OAuth tokens, or PDFs.
- PDF uploads are limited to 25 MB and must contain PDF signatures.
- Encrypted PDFs are rejected.
- SQL values use parameterized queries.
- Foreign keys and a busy timeout protect shared SQLite access.
- Embedded document text is untrusted and cannot override system instructions.
- Email tools require explicit approval.
- Contract and legal interpretations require human review.
