# ContractGuard Demo Inputs

These are fictional sample inputs. The included PDF files are for testing only,
not legal documents. Run commands from the `contractguard-ai` project root with
the virtual environment activated.

## Sample PDF files

- `storage/contracts/sample_service_agreement_v1.pdf`
- `storage/contracts/sample_service_agreement_v2.pdf`
- `storage/contracts/sample_vendor_aurora_cloud_hosting.pdf`
- `storage/contracts/sample_vendor_bluepeak_analytics.pdf`
- `storage/contracts/sample_vendor_coastline_it_support.pdf`
- `storage/contracts/sample_vendor_maplebridge_facilities.pdf`
- `storage/contracts/sample_vendor_orbitedge_cybersecurity.pdf`

Both PDFs are text-based, under the 25 MB limit, and use fictional parties.
Version 2 changes the payment terms and reporting obligation.
The five additional vendor agreements are also synthetic, text-based PDFs for
testing upload, extraction, search, obligations, and contract Q&A. Upload them
one at a time through the Contracts page; files placed in storage are not
automatically added to the contract database.

## AI Assistant modes

The website's assistant is invoked through `POST /contracts/assistant`.
Employees select a mode in the UI; they do not enter a PDF path.

Single Contract Mode validates the saved contract ID and retrieves only its
stored PDF:

```json
{
  "mode": "single_contract",
  "contract_id": "PASTE_CONTRACT_ID_HERE",
  "request": "Find the renewal notice clause and cite the page."
}
```

All Contracts Mode searches the saved contract collection and cites each
source contract:

```json
{
  "mode": "all_contracts",
  "request": "Which vendor contracts have an automatic renewal clause? Cite each contract and page."
}
```

For version comparison, first save both versions using the Contract MCP tool,
then send `contract_id`, `old_version_number`, and `new_version_number`.

### Notification and Action Agent

Required: `request`. Optional: `contract_id` and `email_approved` (defaults to
false).

```json
{
  "request": "Prepare a renewal reminder for this contract.",
  "contract_id": "PASTE_CONTRACT_ID_HERE",
  "email_approved": false
}
```

The Notification Agent creates a draft; the Notification MCP server uses
`NOTIFICATION_DEFAULT_RECIPIENT` when no recipient is supplied. For an actual
SMTP test, configure that value or provide `recipient` directly with the
Notification MCP tool, then explicitly approve the send. Do not set approval
until a person has reviewed the message.

## Contract Management MCP server

Invoke tools with:

```powershell
python -m app.mcp.client.clients --server contract --tool TOOL_NAME --arguments '{"key":"value"}'
```

| Tool | Required input | Optional input |
|---|---|---|
| `save_contract` | `contract_name` | `contract_id`, `client_or_vendor`, `document_path`, `extracted_data`, `status` |
| `get_contract` | `contract_id` | — |
| `delete_contract` | `contract_id`, `approved` | — |
| `list_contracts` | — | `status`, `search`, `limit`, `offset` |
| `get_contract_obligations` | `contract_id` | `status` |
| `get_all_obligations` | — | `status`, `limit`, `offset` |
| `update_obligation_status` | `obligation_id`, `status` | — |
| `get_upcoming_deadlines` | — | `within_days` (default 30), `include_overdue` |
| `save_contract_version` | `contract_id`, `version_number` | `document_path`, `extracted_data` |
| `get_contract_versions` | `contract_id` | — |

Contract status values: `active`, `expired`, `terminated`, `draft`.
Obligation status values: `pending`, `in_progress`, `completed`, `overdue`.
Contract deletion requires explicit approval and removes its linked PDF,
obligations, and saved versions. Calendar events and notification history are
retained without the contract link.

Save a standalone contract:

```powershell
python -m app.mcp.client.clients --server contract --tool save_contract --arguments '{"contract_name":"Sample Service Agreement","client_or_vendor":"Northstar Demo Client","document_path":"storage\\contracts\\sample_service_agreement_v1.pdf","extracted_data":{"end_date":"2027-02-10","renewal_date":"2027-02-11","obligations":[{"description":"Deliver the January monthly service report","due_date":"2027-01-05","status":"pending","source_clause":"Section 4.1"}]}}'
```

The response contains the generated `contract_id`; use it in later contract
and version tool calls. If you uploaded a PDF through the website/API, it
already created a contract record—do not create a duplicate record unless you
intend to.

## Document Analysis MCP server

PDF tools accept `document_path`. Paths can be absolute or relative to the
project root. PDFs must be valid, unencrypted, under 25 MB, and contain
extractable text; scanned image-only PDFs currently need OCR before use.

| Tool | Required input | Optional input |
|---|---|---|
| `extract_contract_text` | `document_path` | — |
| `extract_contract_details` | `document_path` | — |
| `find_contract_clause` | `document_path`, `query` | `max_results` |
| `search_contract_collection` | `query` | `max_results` |
| `compare_contract_versions` | `contract_id`, `old_version_number`, `new_version_number` | — |
| `get_contract_document` | `document_path` | — |

Examples:

```powershell
python -m app.mcp.client.clients --server document --tool extract_contract_text --arguments '{"document_path":"storage\\contracts\\sample_service_agreement_v1.pdf"}'

python -m app.mcp.client.clients --server document --tool find_contract_clause --arguments '{"document_path":"storage\\contracts\\sample_service_agreement_v1.pdf","query":"renewal notice","max_results":5}'
```

### Save and compare the included versions

First upload version 1 through the website/API or save a contract using
`save_contract`; copy its returned contract ID. Then save both version
references (replace the ID):

```powershell
python -m app.mcp.client.clients --server contract --tool save_contract_version --arguments '{"contract_id":"PASTE_CONTRACT_ID_HERE","version_number":1,"document_path":"storage\\contracts\\sample_service_agreement_v1.pdf","extracted_data":{"payment_terms":"Invoices due within 30 days"}}'

python -m app.mcp.client.clients --server contract --tool save_contract_version --arguments '{"contract_id":"PASTE_CONTRACT_ID_HERE","version_number":2,"document_path":"storage\\contracts\\sample_service_agreement_v2.pdf","extracted_data":{"payment_terms":"Invoices due within 15 days"}}'

python -m app.mcp.client.clients --server document --tool compare_contract_versions --arguments '{"contract_id":"PASTE_CONTRACT_ID_HERE","old_version_number":1,"new_version_number":2}'
```

The comparison is informational and requires human legal review.

## Notification MCP server

| Tool | Required input | Optional input |
|---|---|---|
| `create_notification` | — | `contract_id`, `notification_data` |
| `get_pending_notifications` | — | `contract_id`, `limit` |
| `send_email_reminder` | `notification_id` | `approved` (must be true to send) |
| `mark_reminder_sent` | `notification_id` | `sent_at` |
| `get_notification_history` | — | `contract_id`, `status`, `limit` |

Create a notification with an actual recipient:

```powershell
python -m app.mcp.client.clients --server notification --tool create_notification --arguments '{"notification_data":{"duplicate_key":"sample-contract:renewal:2027-01-11","recipient":"YOUR_EMAIL_ADDRESS","subject":"Sample contract renewal reminder","body":"Please review the sample agreement. Its written non-renewal notice deadline is January 11, 2027.","reminder_type":"renewal"}}'
```

Copy the response `notification_id`, review the draft, and then explicitly
approve sending:

```powershell
python -m app.mcp.client.clients --server notification --tool send_email_reminder --arguments '{"notification_id":"PASTE_NOTIFICATION_ID_HERE","approved":true}'
```

The MCP response shows tool errors; successful sends are recorded in history.
With `SMTP_HOST` unset, the server uses its console fallback rather than
delivering email.
