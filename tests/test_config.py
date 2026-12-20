import pytest
from pydantic import ValidationError

from newsroom.config import Config, in_hours, load_config

from .conftest import make_config


def test_env_expansion(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123:abc")
    monkeypatch.setenv("ADMINS", "11,22")
    path = tmp_path / "config.yaml"
    path.write_text(
        "telegram: {bot_token: '${BOT_TOKEN}', channel: '${CHANNEL:-@fallback}', admins: '${ADMINS}'}\n"
        "llm: {provider: ollama, model: m}\n"
    )
    cfg = load_config(path)
    assert cfg.telegram.bot_token == "123:abc"
    assert cfg.telegram.channel == "@fallback"
    assert cfg.telegram.admins == [11, 22]


def test_example_configs_are_valid(monkeypatch):
    for name in ("BOT_TOKEN", "CHANNEL", "ADMINS", "LLM_API_KEY"):
        monkeypatch.setenv(name, "1")
    for path in ("config.example.yaml", "examples/lithuania-news.yaml", "examples/crypto-news.yaml"):
        assert load_config(path).sources


def test_api_key_required_for_cloud_providers():
    with pytest.raises(ValidationError):
        Config.model_validate({"telegram": {"bot_token": "x", "channel": "@c"}, "llm": {"provider": "gemini"}})


def test_unique_source_names():
    with pytest.raises(ValidationError):
        make_config(sources=[{"name": "A", "url": "x"}, {"name": "A", "url": "y"}])


@pytest.mark.parametrize("window,hour,expected", [
    ("8-22", 8, True), ("8-22", 22, False), ("8-22", 3, False), ("22-6", 23, True), ("22-6", 5, True),
    ("22-6", 12, False), ("", 4, True),
])
def test_in_hours(window, hour, expected):
    assert in_hours(window, hour) is expected
