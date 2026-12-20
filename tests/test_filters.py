import time

from newsroom.config import Filters
from newsroom.filters import is_duplicate, similarity, skip_reason
from newsroom.storage import Item


def test_similarity_detects_same_story():
    a = "OpenAI releases GPT-6 with longer context window"
    b = "GPT-6 released by OpenAI: context window gets longer"
    assert similarity(a, b) >= 0.6
    assert similarity(a, "Apple delays new iPhone launch in Europe") < 0.3


def test_duplicate_ignores_accents_and_case():
    assert is_duplicate("Seimas priėmė mokesčių reformą", ["SEIMAS PRIEME MOKESCIU REFORMA"], 0.6)


def test_skip_reasons():
    f = Filters(max_age_hours=2, skip_url_parts=["/sport/"], skip_keywords=["horoscope"])
    now = time.time()
    assert skip_reason(Item("s", "t", "http://x/sport/1"), f, now) == "url"
    assert skip_reason(Item("s", "Daily horoscope", "http://x/1"), f, now) == "keyword"
    assert skip_reason(Item("s", "t", "http://x/2", published_at=now - 3 * 3600), f, now) == "stale"
    assert skip_reason(Item("s", "Real news", "http://x/3", published_at=now - 600), f, now) is None
