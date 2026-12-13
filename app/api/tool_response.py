import json
from typing import Any


def payload_from_tool_result(result: dict[str, Any]) -> dict[str, Any]:
    content = result.get("content", {})
    if isinstance(content, dict):
        items = content.get("content")
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    try:
                        payload = json.loads(item["text"])
                    except json.JSONDecodeError:
                        continue
                    if isinstance(payload, dict):
                        return payload
        return content
    return {}


def tool_error_message(
    result: dict[str, Any],
    fallback: str,
) -> str:
    payload = payload_from_tool_result(result)
    if payload.get("error"):
        return str(payload["error"])[:1500]
    content = result.get("content", {})
    if isinstance(content, dict):
        items = content.get("content")
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    text = item.get("text")
                    if isinstance(text, str) and text.strip():
                        return text.strip()[:1500]
    return fallback
