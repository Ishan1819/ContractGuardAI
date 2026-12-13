# ContractGuard AI Architecture

This document describes the current implementation in `new/contractguard-ai`.
It covers the web application, LangChain and LangGraph usage, agents, MCP
servers and clients, tools, storage, and the main request flows.

ContractGuard AI is a local contract-management and contract-intelligence
application. It is a demonstration and decision-support system, not legal
advice; extracted information and analysis should be reviewed by a person.

## At a glance

| Component | Count | Role |
| --- | ---: | --- |
| FastAPI application | 1 | Serves the API and frontend |
| LangGraph agent nodes | 4 | Route and handle document, contract, notification, and calendar work |
| MCP servers | 4 | Expose business capabilities through the MCP protocol |
| MCP tools | 30 | Typed operations discovered from the four servers |
| Persistent database | 1 SQLite database | Stores contracts, obligations, reminders, and event tracking |
| Frontend | 1 vanilla HTML/CSS/JavaScript app | User interface; no frontend framework |

The graph also contains a router node and a finalization node. Those are
workflow nodes, not additional agents.

## System overview

```text
Browser
  HTML + CSS + vanilla JavaScript
          |
          | HTTP / JSON
          v
FastAPI application (app/main.py)
  API routes + application lifecycle
          |
          | WorkflowState
          v
LangGraph: ContractGuardOrchestrator
  START -> router -> selected agent node(s) -> finalize -> END
             |             |
             |             +-- ContractDocumentAgent
             |             +-- ContractIntelligenceAgent
             |             +-- NotificationActionAgent
             |             `-- GoogleCalendarAgent
             |
             `-- LangChain model classifies requests when needed
                           |
                           v
MCPManager (one MCP client session per server)
  tools/list during startup; tools/call for operations
          |
          +-- Contract Management MCP Server
          +-- Document Analysis MCP Server
          +-- Notification MCP Server
          `-- Google Calendar MCP Server
                 |                  |
                 v                  v
          Shared SQLite DB     Google Calendar API
          storage/data.db      OAuth-protected

Other persisted files:
  storage/contracts/       Uploaded PDF files
  storage/extracted_text/  Extracted document text
```

The application starts each MCP server as a local subprocess using STDIO
transport. Agents call operations through `MCPManager`; they do not bypass MCP
to call the server's business services directly.

## Main components

### Frontend

The frontend is in `frontend/`:

- `index.html` defines the application pages and forms.
- `styles.css` provides the layout and responsive styling.
- `app.js` calls the API, renders results, and manages page-level interaction.

It includes the dashboard, contract upload and browsing, obligations,
notifications, calendar, and AI Assistant views. FastAPI serves the frontend,
so a separate JavaScript build system or web server is not required.

### FastAPI application and routes

`app/main.py` creates the FastAPI application. During its lifespan it:

1. Creates an `MCPManager`.
2. Connects to all configured MCP servers and discovers their tools.
3. Creates the `ContractGuardOrchestrator` with that manager.
4. Closes the MCP sessions and subprocess streams during shutdown.

The route modules in `app/api/routes/` provide HTTP-facing operations:

- `contracts.py`: upload, list, retrieve, re-extract, delete, and assistant
  requests.
- `calendar.py`: list/retrieve events and submit calendar-assistant requests.
- `notifications.py`: pending/history views and approved email sending.
- `obligations.py`: obligation and upcoming-deadline views.
- `dashboard.py`: summary metrics.

The API validates incoming requests and prepares the shared workflow state
before invoking the graph. The assistant routes return agent results and the
final answer to the frontend.

### LangGraph orchestrator

`ContractGuardOrchestrator` in `app/agents/orchestrator.py` builds a
`StateGraph` over the `WorkflowState` type in `app/agents/state.py`.

The graph has six nodes:

1. `router`
2. `document_agent`
3. `intelligence_agent`
4. `notification_agent`
5. `google_calendar_agent`
6. `finalize`

The router chooses a route from the user's request and context. Calendar
requests go to the calendar agent; document tasks go to the document agent;
contract questions go to the intelligence agent; and email/reminder work goes
to the notification agent. A `mixed` route can fan out to document,
intelligence, and notification nodes. Agent results are combined by
`finalize` into `final_answer`.

`WorkflowState` carries fields shared across nodes, including the request,
contract/document context, selected mode, approval values, agent results, and
any prior assistant answer used for a follow-up email request. The graph is
compiled once when the orchestrator is created and invoked asynchronously for
requests.

### LangChain and model use

LangChain is used to configure and call the model, not to connect directly to
the application database or external business APIs.

- `app/agents/llm_config.py` creates a `ChatOpenAI` instance configured for the
  NVIDIA OpenAI-compatible endpoint. Model and connection settings come from
  application configuration and environment variables.
- The router uses LangChain structured output with a Pydantic route-decision
  model when classification is needed.
- The calendar planner uses structured output validated against
  `CalendarAction`.
- Document and intelligence agents use model responses to summarize or answer
  from retrieved evidence.
- The notification agent drafts ordinary reminder text; for an email of a
  prior answer, it preserves that answer and renders supported Markdown tables
  into escaped HTML.

LangGraph is the orchestration layer: it maintains the state and controls
which agent nodes run. LangChain supplies the model interface used inside
routing, planning, and answer generation.

### Agents

There are **four agent classes** in `app/agents/`. Each receives the shared
`MCPManager`, implements an asynchronous `run(state)` operation, and returns
its result under a named workflow-state key.

| Agent | Main responsibility | Typical MCP use |
| --- | --- | --- |
| `ContractDocumentAgent` | PDF detail extraction, clause lookup, and version comparison | Document Analysis |
| `ContractIntelligenceAgent` | Single-contract and collection Q&A grounded in contract evidence | Contract Management and Document Analysis |
| `NotificationActionAgent` | Prepare notification drafts and send only through the approved notification flow | Notification |
| `GoogleCalendarAgent` | Plan, propose, and execute calendar reads and approved event changes | Google Calendar |

The agent class is separate from the MCP server. An agent interprets the task
and sequences MCP calls; the server owns and validates the corresponding
business operation.

### MCP client

`app/mcp/client/manager.py` implements the shared MCP client using the official
Python MCP SDK:

- `SERVER_CONFIGS` maps logical server names to Python module entry points.
- Each server is started with the current Python interpreter and project root
  as its working directory.
- A `ClientSession` is initialized for each STDIO connection.
- `session.list_tools()` discovers tool names, descriptions, and JSON input
  schemas. The manager stores these in its runtime tool registry.
- `call_tool(server_name, tool_name, arguments)` checks that the tool was
  discovered, then invokes `session.call_tool(...)`.
- `close()` shuts down sessions and server subprocesses.

Agents use logical server names such as `contract`, `document`,
`notification`, and `google_calendar`. The manager routes those calls to the
corresponding MCP session.

### MCP servers and tool creation

The servers live under `app/mcp/servers/`. Each server has its own package and
typically separates responsibilities into:

- `server.py`: constructs an MCP server, dependencies, and STDIO entry point.
- `tools.py`: registers the public MCP tools.
- `models.py`: validates structured inputs where applicable.
- `services.py`: implements the operation and coordinates APIs/repositories.

Tools are registered with the Python SDK's `@server.tool(...)` decorator.
Typed function arguments, `typing.Annotated`, and Pydantic `Field` constraints
define the input schema exposed by `tools/list`. Tool functions validate inputs,
call a service, and return a structured result or an MCP tool error.

To add a tool, follow the server's existing pattern:

1. Define and validate its input in the appropriate model or typed function
   arguments.
2. Implement the operation in the server's service layer, reusing shared
   repositories and configuration.
3. Register a named tool with a clear description in `tools.py`.
4. Add tests for validation, success, and relevant failure paths.
5. Confirm the client discovers it through `tools/list` and can invoke it
   through `tools/call`.

#### Current MCP servers and tools

**Contract Management** (`contract_server`) — 10 tools:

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

**Document Analysis** (`document_server`) — 6 tools:

- `extract_contract_text`
- `extract_contract_details`
- `find_contract_clause`
- `search_contract_collection`
- `compare_contract_versions`
- `get_contract_document`

**Notification** (`notification_server`) — 6 tools:

- `send_email_reminder`
- `get_pending_notifications`
- `mark_reminder_sent`
- `get_notification_history`
- `create_notification`
- `delete_notification`

Email delivery is gated by explicit approval. When SMTP is not configured, the
server can use its labelled console-preview fallback.

**Google Calendar** (`google_calendar_server`) — 8 tools:

- `create_calendar_event`
- `get_calendar_events`
- `get_event_details`
- `update_calendar_event`
- `delete_calendar_event`
- `check_calendar_availability`
- `create_deadline_reminder`
- `find_contract_events`

Calendar writes require explicit approval. Meeting availability is checked
before creation, and vendor obligations remain the vendor's responsibility;
an internal calendar reminder can be used to monitor them. Google Calendar API
access uses OAuth configuration and a saved token; secrets and token files
should remain private.

## Data and persistence

The application uses a single SQLite database, normally
`storage/data.db`. The `ContractRepository` and database initialization code
are in `app/database/`.

The schema includes:

- `contracts`: contract metadata, dates, status, document path, and JSON
  `extracted_data`.
- `obligations`: JSON obligation details, status, due date, and optional
  employee assignment.
- `contract_versions`: numbered versions and their JSON extracted details.
- `notifications`: JSON notification content, status, and sent timestamp.
- `employees`: JSON employee details.
- `calendar_events`: Google event and calendar IDs, linked contract ID, event
  type, JSON event data, status, and duplicate-prevention key.

Foreign keys, indexes, parameterized SQL, and unique calendar-event indexes
support integrity and deduplication. Uploaded PDFs are files referenced by
path rather than database blobs. Extracted document text is stored separately
under `storage/extracted_text/`.

## Request flows

### Contract upload and extraction

1. The browser uploads a PDF to the contract upload API.
2. The API validates the upload and stores the file under
   `storage/contracts/`.
3. The Document Analysis MCP server uses PyMuPDF to validate and extract PDF
   text, then uses the configured model for structured details and explicit
   obligations.
4. The API/agent saves contract records and obligations through Contract
   Management MCP tools.
5. The frontend displays the saved contract and extracted information.

Scanned/image-only documents need OCR; the current text extractor cannot read
text that exists only in page images.

### Contract question and answer

1. The browser submits the question and selected mode (single contract or all
   contracts) to the assistant API.
2. The API places the request, contract context, and mode in `WorkflowState`.
3. The router selects the Contract Intelligence Agent.
4. The agent retrieves contract records, obligations, deadlines, and/or clause
   evidence through the relevant MCP tools.
5. LangChain generates an answer constrained to the retrieved evidence; source
   contract and page citations are included when available.
6. The graph finalizes the result and the frontend displays it.

### Notification or email

The Notification Agent prepares a draft through the Notification MCP server.
The notification is stored in SQLite and presented as pending. Sending requires
an explicit approval request; an ordinary draft is not silently emailed.

For a follow-up email request, the frontend supplies the preceding assistant
answer and question as context. The router distinguishes sharing that answer
from creating a new reminder, and the notification agent saves the original
answer as the email text with an HTML-rendered table where applicable.

### Google Calendar request

1. The user submits a calendar request through the calendar API or AI
   Assistant.
2. The router selects `GoogleCalendarAgent`.
3. The agent plans a typed `CalendarAction`, asking for missing details where
   needed.
4. Read operations use the discovered Calendar MCP tools. Creates, updates,
   and deletes are proposed first and require explicit approval before the
   mutating MCP call.
5. The Calendar MCP service calls the Google Calendar API using OAuth and
   records event IDs and contract links in the existing SQLite database.

## Running and testing

From the project directory:

```powershell
python -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000`; FastAPI serves both the API and frontend. The
interactive API documentation is at `http://127.0.0.1:8000/docs`.

Run the test suite with:

```powershell
python -m pytest -q
```

The test suite includes MCP tool discovery and invocation, database and
repository behavior, agent routing, API workflows, document handling,
notification approval, and calendar operations.
