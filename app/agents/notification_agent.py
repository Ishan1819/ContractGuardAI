import hashlib
import html
import json
import logging
import re
from typing import Any

from app.mcp.client.manager import MCPManager

from .llm_config import get_chat_model
from .prompts import NOTIFICATION_AGENT_PROMPT
from .state import WorkflowState


logger = logging.getLogger("contractguard.agent.notification")


class NotificationActionAgent:
    def __init__(self, mcp_manager: MCPManager) -> None:
        self.mcp_manager = mcp_manager

    async def run(self, state: WorkflowState) -> dict[str, Any]:
        result: dict[str, Any] = {"agent": "notification_action"}
        approved = bool(state.get("email_approved", False))

        if state.get("email_previous_answer"):
            previous_answer = str(state.get("prior_assistant_answer") or "").strip()
            if not previous_answer:
                error = (
                    "There is no previous assistant answer available to email. "
                    "Run the report in this chat first."
                )
                result.update(
                    {
                        "error": error,
                        "summary": error,
                        "approval_required": False,
                    }
                )
                return {"notification_result": result}
            notification_data = self._previous_answer_email_data(
                previous_answer,
                str(state.get("prior_assistant_question") or ""),
                str(state.get("request", "")),
            )
        else:
            try:
                model = get_chat_model()
                draft = model.invoke(
                    f"{NOTIFICATION_AGENT_PROMPT}\n\n"
                    f"Prepare an evidence-based reminder draft for:\n"
                    f"{state.get('request', '')}\n"
                    f"Contract ID: {state.get('contract_id')}\n"
                    "Do not claim a deadline was calculated unless supporting MCP data is included."
                )
                draft_text = str(getattr(draft, "content", draft))
            except Exception as exc:
                logger.error(
                    "Notification draft generation failed (%s)",
                    type(exc).__name__,
                )
                error = (
                    "Notification draft generation failed "
                    f"({type(exc).__name__}); no reminder was saved."
                )
                result.update(
                    {
                        "error": error,
                        "summary": error,
                        "approval_required": False,
                    }
                )
                return {"notification_result": result}

            notification_data = {
                "duplicate_key": (
                    f"workflow:{state.get('contract_id') or 'general'}:"
                    f"{state.get('request', '')[:100]}"
                ),
                "subject": "ContractGuard reminder",
                "body": draft_text,
                "reminder_type": "workflow",
            }

        created = await self.mcp_manager.call_tool(
            "notification",
            "create_notification",
            {
                "contract_id": state.get("contract_id"),
                "notification_data": notification_data,
            },
        )
        result["created"] = created

        if created.get("is_error"):
            error = self._tool_error_message(created)
            result.update(
                {
                    "error": error,
                    "summary": f"Notification draft was not saved: {error}",
                    "approval_required": False,
                    "sent": None,
                }
            )
            return {"notification_result": result}

        payload = self._tool_payload(created)
        notification = payload.get("notification")
        if not isinstance(notification, dict):
            error = "Notification MCP returned no saved notification record."
            result.update(
                {
                    "error": error,
                    "summary": error,
                    "approval_required": False,
                    "sent": None,
                }
            )
            return {"notification_result": result}

        notification_id = notification.get("notification_id")
        status = notification.get("status")
        result["notification"] = notification
        result["notification_id"] = notification_id
        if status == "sent":
            result.update(
                {
                    "summary": (
                        "This matching reminder was already sent; see Sent history."
                    ),
                    "already_sent": True,
                    "approval_required": False,
                    "sent": notification,
                }
            )
            return {"notification_result": result}
        if status != "pending" or not notification_id:
            error = "Notification MCP did not return a pending reminder."
            result.update(
                {
                    "error": error,
                    "summary": error,
                    "approval_required": False,
                    "sent": None,
                }
            )
            return {"notification_result": result}

        result["approval_required"] = not approved
        if not approved:
            result["summary"] = (
                "Notification draft saved to Pending reminders. It has not been sent."
            )
            result["sent"] = None
            return {"notification_result": result}

        sent = await self.mcp_manager.call_tool(
            "notification",
            "send_email_reminder",
            {
                "notification_id": notification_id,
                "approved": True,
            },
        )
        result["sent"] = sent
        if sent.get("is_error"):
            error = self._tool_error_message(sent)
            result["error"] = error
            result["summary"] = f"Notification was saved but could not be sent: {error}"
        else:
            result["summary"] = "Notification sent after approval."

        return {"notification_result": result}

    @staticmethod
    def _previous_answer_email_data(
        answer: str,
        previous_question: str,
        request: str,
    ) -> dict[str, Any]:
        recipient_match = re.search(
            r"(?<![\w.+-])[\w.!#$%&'*+/=?^_`{|}~-]+@"
            r"(?:[\w-]+\.)+[A-Za-z]{2,}(?![\w.-])",
            request,
        )
        recipient = recipient_match.group(0) if recipient_match else None
        question = re.sub(r"\s+", " ", previous_question).strip()
        subject = (
            f"ContractGuard report: {question}"
            if question
            else "ContractGuard assistant report"
        )[:255]
        recipient_key = recipient.casefold() if recipient else "default"
        answer_hash = hashlib.sha256(answer.encode("utf-8")).hexdigest()
        return {
            "duplicate_key": f"assistant-answer:{answer_hash}:{recipient_key}",
            "recipient": recipient,
            "subject": subject,
            "body": answer,
            "html_body": NotificationActionAgent._markdown_email_html(answer),
            "reminder_type": "assistant_answer",
        }

    @staticmethod
    def _markdown_email_html(markdown_text: str) -> str:
        def inline(text: str) -> str:
            escaped = html.escape(text)
            return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)

        def table_cells(line: str) -> list[str] | None:
            stripped = line.strip()
            if not stripped.startswith("|"):
                return None
            stripped = stripped[1:-1] if stripped.endswith("|") else stripped[1:]
            return [cell.strip() for cell in stripped.split("|")]

        blocks: list[str] = []
        lines = markdown_text.splitlines()
        index = 0
        while index < len(lines):
            cells = table_cells(lines[index])
            if cells is not None:
                rows = []
                while index < len(lines):
                    row = table_cells(lines[index])
                    if row is None:
                        break
                    if not all(re.fullmatch(r":?-{3,}:?", cell) for cell in row):
                        rows.append(row)
                    index += 1
                if rows:
                    headers = "".join(
                        f'<th style="border:1px solid #d5dbea;padding:8px;'
                        f'background:#f3f5f9;text-align:left">{inline(cell)}</th>'
                        for cell in rows[0]
                    )
                    body_rows = "".join(
                        "<tr>"
                        + "".join(
                            f'<td style="border:1px solid #d5dbea;padding:8px">'
                            f'{inline(cell)}</td>'
                            for cell in row
                        )
                        + "</tr>"
                        for row in rows[1:]
                    )
                    blocks.append(
                        '<table style="border-collapse:collapse;width:100%;'
                        'margin:12px 0"><thead><tr>'
                        f"{headers}</tr></thead><tbody>{body_rows}</tbody></table>"
                    )
                continue

            line = lines[index].strip()
            index += 1
            if not line:
                continue
            heading = re.match(r"^(#{1,3})\s+(.+)$", line)
            if heading:
                level = len(heading.group(1))
                blocks.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
            elif line.startswith(("- ", "* ")):
                blocks.append(f"<p>&bull; {inline(line[2:])}</p>")
            else:
                blocks.append(f"<p>{inline(line)}</p>")

        return (
            '<!doctype html><html><body style="font-family:Arial,sans-serif;'
            'color:#202938;line-height:1.5">'
            + "".join(blocks)
            + "</body></html>"
        )

    @staticmethod
    def _tool_payload(result: dict[str, Any]) -> dict[str, Any]:
        content = result.get("content")
        if not isinstance(content, dict):
            return {}
        for item in content.get("content", []):
            text = item.get("text") if isinstance(item, dict) else None
            if not isinstance(text, str):
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                return payload
        return {}

    @classmethod
    def _tool_error_message(cls, result: dict[str, Any]) -> str:
        payload = cls._tool_payload(result)
        if payload.get("error"):
            return str(payload["error"])[:1000]
        content = result.get("content")
        if isinstance(content, dict):
            for item in content.get("content", []):
                text = item.get("text") if isinstance(item, dict) else None
                if isinstance(text, str) and text.strip():
                    return text.strip()[:1000]
        return "Notification MCP could not save or send the reminder."
