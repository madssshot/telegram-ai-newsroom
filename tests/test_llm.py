import pytest

from newsroom.config import LLMConfig
from newsroom.llm import LLM, LLMError, extract_json


def test_extract_plain_and_fenced():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('```json\n{"a": 2}\n```') == {"a": 2}


def test_extract_with_chatter_and_braces_in_strings():
    text = 'Sure! Here you go: {"title": "Use {curly} \\"quotes\\"", "n": 3} Hope it helps.'
    assert extract_json(text) == {"title": 'Use {curly} "quotes"', "n": 3}


def test_extract_fails_loudly():
    with pytest.raises(LLMError):
        extract_json("no json here")


@pytest.mark.parametrize("provider,url_part", [
    ("gemini", "generativelanguage.googleapis.com"),
    ("openai", "api.openai.com/v1/chat/completions"),
    ("anthropic", "api.anthropic.com/v1/messages"),
    ("ollama", "localhost:11434/v1/chat/completions"),
])
def test_request_shapes(provider, url_part):
    llm = LLM(LLMConfig(provider=provider, model="m", api_key="k"))
    url, headers, body = llm._request("sys", "user")
    assert url_part in url
    assert "sys" in str(body) and "user" in str(body)


def test_openai_compatible_base_url():
    llm = LLM(LLMConfig(provider="openai", model="m", api_key="k", base_url="https://openrouter.ai/api/v1/"))
    assert llm._request("s", "u")[0] == "https://openrouter.ai/api/v1/chat/completions"


def test_response_parsing():
    assert LLM(LLMConfig(provider="gemini", model="m", api_key="k"))._text(
        {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}) == "{}"
    assert LLM(LLMConfig(provider="anthropic", model="m", api_key="k"))._text(
        {"content": [{"type": "text", "text": "{}"}]}) == "{}"
    assert LLM(LLMConfig(provider="ollama", model="m"))._text(
        {"choices": [{"message": {"content": "{}"}}]}) == "{}"
