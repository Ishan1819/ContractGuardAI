from langchain_openai import ChatOpenAI

from app.config import get_settings


def get_chat_model(*, reasoning_budget: int | None = None) -> ChatOpenAI:
    settings = get_settings()
    return ChatOpenAI(
        model=settings.nvidia_model,
        api_key=settings.nvidia_api_key,
        base_url=settings.nvidia_base_url,
        temperature=settings.temperature,
        top_p=settings.top_p,
        max_tokens=settings.max_tokens,
        extra_body={
            "reasoning_budget": (
                settings.reasoning_budget
                if reasoning_budget is None
                else reasoning_budget
            ),
        },
    )
