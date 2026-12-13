import re
from typing import Any

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from app.mcp.client.manager import MCPManager

from .document_agent import ContractDocumentAgent
from .google_calendar_agent import GoogleCalendarAgent
from .intelligence_agent import ContractIntelligenceAgent
from .llm_config import get_chat_model
from .notification_agent import NotificationActionAgent
from .prompts import ROUTE_PROMPT
from .state import Intent, WorkflowState


class RouteDecision(BaseModel):
    intent: Intent
    email_previous_answer: bool = False


class ContractGuardOrchestrator:
    def __init__(self, mcp_manager: MCPManager) -> None:
        self.mcp_manager = mcp_manager
        self.document_agent = ContractDocumentAgent(mcp_manager)
        self.intelligence_agent = ContractIntelligenceAgent(mcp_manager)
        self.notification_agent = NotificationActionAgent(mcp_manager)
        self.google_calendar_agent = GoogleCalendarAgent(mcp_manager)
        self.graph = self._build_graph()

    async def run(self, state: WorkflowState) -> WorkflowState:
        result = await self.graph.ainvoke(state)
        return result

    def _build_graph(self) -> Any:
        graph = StateGraph(WorkflowState)
        graph.add_node("router", self._router)
        graph.add_node("document_agent", self.document_agent.run)
        graph.add_node("intelligence_agent", self.intelligence_agent.run)
        graph.add_node("notification_agent", self.notification_agent.run)
        graph.add_node("google_calendar_agent", self.google_calendar_agent.run)
        graph.add_node("finalize", self._finalize)

        graph.add_edge(START, "router")
        graph.add_conditional_edges(
            "router",
            self._route_destination,
        )
        graph.add_edge("document_agent", "finalize")
        graph.add_edge("intelligence_agent", "finalize")
        graph.add_edge("notification_agent", "finalize")
        graph.add_edge("google_calendar_agent", "finalize")
        graph.add_edge("finalize", END)
        return graph.compile()

    async def _router(self, state: WorkflowState) -> dict[str, Any]:
        existing = state.get("intent")
        if existing:
            return {"intent": existing}

        request = state.get("request", "").lower()
        if self._is_explicit_calendar_reminder_request(request):
            return {"intent": "calendar_management"}

        if state.get("prior_assistant_answer"):
            try:
                decision = get_chat_model().with_structured_output(
                    RouteDecision
                ).invoke(
                    f"{ROUTE_PROMPT}\n\n"
                    "A previous assistant answer is available: yes.\n"
                    f"Previous question: {state.get('prior_assistant_question', '')}\n"
                    f"Latest request: {state.get('request', '')}"
                )
                if isinstance(decision, dict):
                    decision = RouteDecision.model_validate(decision)
                return {
                    "intent": decision.intent,
                    "email_previous_answer": (
                        decision.email_previous_answer
                        and decision.intent == "notification"
                    ),
                }
            except Exception as exc:
                return self._route_fallback(state, request, exc)

        if re.search(
            r"\b(calendar|meeting|schedule(?:d)?|availability|event|invite|"
            r"reschedule|appointment)\b",
            request,
        ):
            return {"intent": "calendar_management"}
        if state.get("mode") in {"single_contract", "all_contracts"}:
            if self._is_notification_request(request):
                return {
                    "intent": "notification",
                    "email_previous_answer": self._references_previous_answer(request),
                }
            return {"intent": "contract_intelligence"}
        if any(
            word in request
            for word in ("pdf", "clause", "extract", "compare", "document")
        ):
            if any(
                word in request
                for word in ("renew", "contract", "deadline", "obligation")
            ):
                return {"intent": "mixed"}
            return {"intent": "document_processing"}
        if self._is_notification_request(request):
            return {
                "intent": "notification",
                "email_previous_answer": self._references_previous_answer(request),
            }
        if any(
            word in request
            for word in (
                "renew",
                "expiration",
                "expire",
                "contract",
                "deadline",
                "obligation",
                "payment",
                "termination",
            )
        ):
            return {"intent": "contract_intelligence"}

        try:
            decision = get_chat_model().with_structured_output(
                RouteDecision
            ).invoke(f"{ROUTE_PROMPT}\n\nRequest: {state.get('request', '')}")
            if isinstance(decision, dict):
                decision = RouteDecision.model_validate(decision)
            return {"intent": decision.intent}
        except Exception as exc:
            return {
                "intent": "contract_intelligence",
                "errors": [f"Router fallback: {type(exc).__name__}: {exc}"],
            }

    @staticmethod
    def _is_notification_request(request: str) -> bool:
        return bool(
            re.search(
                r"\b(email|e-mail|mail|reminder|notify|notification|send|"
                r"forward|share|inbox|copy|message|deliver)\b",
                request,
            )
        )

    @staticmethod
    def _is_explicit_calendar_reminder_request(request: str) -> bool:
        if re.search(r"\b(email|e-mail|mail|inbox)\b", request):
            return False
        return bool(
            re.search(
                r"\b(?:create|add|set|schedule|put)\b.{0,100}\breminder\b"
                r".{0,40}\b(?:on|for)\s+\d{4}-\d{2}-\d{2}\b",
                request,
            )
        )

    @staticmethod
    def _references_previous_answer(request: str) -> bool:
        delivery_intent = re.search(
            r"\b(email|e-mail|mail|send|forward|share|inbox|copy|deliver)\b",
            request,
        )
        answer_reference = re.search(
            r"\b(this|that|it|above|previous|answer|table|report|result|"
            r"summary|comparison|findings)\b",
            request,
        )
        new_reminder = re.search(r"\b(new|another)\s+(reminder|notification)\b", request)
        return bool(delivery_intent and answer_reference and not new_reminder)

    @classmethod
    def _route_fallback(
        cls,
        state: WorkflowState,
        request: str,
        error: Exception,
    ) -> dict[str, Any]:
        if cls._is_explicit_calendar_reminder_request(request):
            return {
                "intent": "calendar_management",
                "errors": [f"Router fallback: {type(error).__name__}"],
            }
        if cls._is_notification_request(request):
            return {
                "intent": "notification",
                "email_previous_answer": (
                    bool(state.get("prior_assistant_answer"))
                    and cls._references_previous_answer(request)
                ),
                "errors": [f"Router fallback: {type(error).__name__}"],
            }
        if re.search(
            r"\b(calendar|meeting|schedule(?:d)?|availability|event|invite|"
            r"reschedule|appointment)\b",
            request,
        ):
            return {
                "intent": "calendar_management",
                "errors": [f"Router fallback: {type(error).__name__}"],
            }
        return {
            "intent": "contract_intelligence",
            "errors": [f"Router fallback: {type(error).__name__}"],
        }

    @staticmethod
    def _route_destination(state: WorkflowState) -> list[str]:
        intent = state.get("intent", "contract_intelligence")
        if intent == "mixed":
            return ["document_agent", "intelligence_agent", "notification_agent"]
        if intent == "document_processing":
            return ["document_agent"]
        if intent == "notification":
            return ["notification_agent"]
        if intent == "calendar_management":
            return ["google_calendar_agent"]
        return ["intelligence_agent"]

    async def _finalize(self, state: WorkflowState) -> dict[str, Any]:
        summaries: list[str] = []
        document = state.get("document_result")
        intelligence = state.get("intelligence_result")
        notification = state.get("notification_result")
        calendar = state.get("calendar_result")

        if document:
            summaries.append(
                str(
                    document.get("summary")
                    or document.get("error")
                    or "Document analysis completed."
                )
            )
        if intelligence:
            summaries.append(
                str(
                    intelligence.get("summary")
                    or intelligence.get("error")
                    or "Contract intelligence completed."
                )
            )
        if notification:
            notification_summary = (
                notification.get("summary")
                or notification.get("error")
                or (
                    "Notification prepared."
                    if notification.get("approval_required")
                    else "Notification workflow completed."
                )
            )
            summaries.append(str(notification_summary))
        if calendar:
            summaries.append(
                str(
                    calendar.get("summary")
                    or calendar.get("error")
                    or "Calendar request completed."
                )
            )
        if not summaries:
            summaries.append("No agent result was produced.")

        return {
            "final_answer": "\n\n".join(summaries),
        }
