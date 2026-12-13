from app.config import get_settings
from app.agents.llm_config import get_chat_model


def test_settings_load_from_environment():
    settings = get_settings()
    assert settings.nvidia_model
    assert settings.nvidia_base_url
    assert settings.nvidia_api_key.get_secret_value()


def test_chat_model_is_configured():
    model = get_chat_model()
    assert model.model_name
