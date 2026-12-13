from typing import Any

from app.mcp.client.manager import MCPManager

from .llm_config import get_chat_model
from .prompts import DOCUMENT_AGENT_PROMPT
from .state import WorkflowState


class ContractDocumentAgent:
    def __init__(self, mcp_manager: MCPManager) -> None:
        self.mcp_manager = mcp_manager

    async def run(self, state: WorkflowState) -> dict[str, Any]:
        result: dict[str, Any] = {"agent": "contract_document"}
        document_path = state.get("document_path")
        contract_id = state.get("contract_id")
        query = state.get("query")

        try:
            if document_path and query:
                result["operation"] = "find_contract_clause"
                response = await self.mcp_manager.call_tool(
                    "document",
                    "find_contract_clause",
                    {
                        "document_path": document_path,
                        "query": query,
                        "max_results": 5,
                    },
                )
            elif document_path:
                result["operation"] = "extract_contract_details"
                response = await self.mcp_manager.call_tool(
                    "document",
                    "extract_contract_details",
                    {"document_path": document_path},
                )
            elif contract_id and state.get("old_version_number") and state.get("new_version_number"):
                result["operation"] = "compare_contract_versions"
                response = await self.mcp_manager.call_tool(
                    "document",
                    "compare_contract_versions",
                    {
                        "contract_id": contract_id,
                        "old_version_number": state["old_version_number"],
                        "new_version_number": state["new_version_number"],
                    },
                )
            else:
                response = {
                    "is_error": True,
                    "content": {
                        "error": "A document path or two saved version numbers are required."
                    },
                }

            if response["is_error"]:
                result["error"] = "Document tool returned an MCP error."
                result["details"] = response["content"]
            else:
                result["details"] = response["content"]
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"

        if result.get("details"):
            try:
                model = get_chat_model()
                summary = model.invoke(
                    f"{DOCUMENT_AGENT_PROMPT}\n\n"
                    f"User request: {state.get('request', '')}\n"
                    f"Verified MCP result:\n{result['details']}"
                )
                result["summary"] = str(getattr(summary, "content", summary))
            except Exception as exc:
                result["summary_error"] = f"{type(exc).__name__}: {exc}"

        return {"document_result": result}
