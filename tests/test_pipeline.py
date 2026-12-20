import time

from newsroom.pipeline import Newsroom
from newsroom.storage import Item

from .conftest import FakeLLM, FakeNotifier, FakePublisher, fake_fetcher, make_config, run

NOW = time.time()


def news(*specs):
    return [Item(source=src, title=title, link=f"https://ex.com/{i}", summary="text", published_at=NOW - 600,
                 image=f"https://img.test/{i}.jpg")
            for i, (src, title) in enumerate(specs)]


def make_room(storage, items, llm, **cfg):
    notifier, publisher = FakeNotifier(), FakePublisher()
    room = Newsroom(make_config(**cfg), storage, llm, publisher, notifier, fetcher=fake_fetcher(items))
    return room, notifier, publisher


def test_cycle_scores_and_sends_cards(storage):
    items = news(("A", "Central bank raises rates"), ("A", "Election results announced"),
                 ("B", "Weather is mild"), ("B", "Museum opens wing"))
    llm = FakeLLM(scores={"Central bank raises rates": 3, "Election results announced": 2,
                          "Weather is mild": 0, "Museum opens wing": 1})
    room, notifier, _ = make_room(storage, items, llm)
    run(room.cycle())
    # max_per_source=1: only one card from source A; "Museum opens wing" scored 1 * weight 1.5 = 2
    assert [c.title for c in notifier.cards] == ["Central bank raises rates", "Museum opens wing"]
    statuses = {i.title: i.status for i in storage.items(("carded", "scored", "low"), limit=10)}
    assert statuses == {"Central bank raises rates": "carded", "Museum opens wing": "carded",
                        "Election results announced": "scored", "Weather is mild": "low"}


def test_known_links_are_not_scored_twice(storage):
    items = news(("A", "Story"))
    llm = FakeLLM(scores={"Story": 3})
    room, notifier, _ = make_room(storage, items, llm)
    run(room.cycle())
    run(room.cycle())
    assert len([c for c in llm.calls if "NEW ITEMS" in c[1]]) == 1
    assert len(notifier.cards) == 1


def test_duplicates_dropped_before_and_by_llm(storage):
    items = news(("A", "Parliament passes new tax law"), ("B", "New tax law passed by parliament"),
                 ("A", "Other event"))
    llm = FakeLLM(scores={"Parliament passes new tax law": 3, "Other event": 3}, dups={"Other event"})
    room, notifier, _ = make_room(storage, items, llm)
    run(room.cycle())
    assert [c.title for c in notifier.cards] == ["Parliament passes new tax law"]
    assert {i.title for i in storage.items("dup")} == {"New tax law passed by parliament", "Other event"}


def test_breaking_goes_first_and_can_auto_publish(storage):
    items = news(("A", "Huge outage at cloud provider"), ("B", "Cloud provider huge outage hits apps"))
    llm = FakeLLM(scores={"Huge outage at cloud provider": 3, "Cloud provider huge outage hits apps": 3},
                  breaking={"Huge outage at cloud provider"})
    room, notifier, publisher = make_room(storage, items, llm, breaking={"auto_publish": True, "min_sources": 2})
    run(room.collect())
    run(room.triage())
    run(room.route())
    assert len(notifier.breaking) == 1 and notifier.breaking[0][1] is True
    assert len(publisher.posts) == 1


def test_publish_item_writes_post_with_poll(storage):
    items = news(("A", "Story"))
    room, _, publisher = make_room(storage, items, FakeLLM(scores={"Story": 3}))
    run(room.cycle())
    item = storage.items("carded")[0]
    item_obj = storage.get_item(item.id)
    storage.update_item(item_obj.id, image="https://ex.com/i.jpg")
    run(room.publish_item(item.id))
    text, image, poll = publisher.posts[0]
    assert text.startswith("📰 <b>Rewritten</b>") and "<b>42</b>" in text and "Sig" in text
    assert image == "https://ex.com/i.jpg"
    assert poll == {"q": "Agree?", "options": ["Yes", "No"]}
    assert storage.get_item(item.id).status == "published"


def test_autopilot_respects_interval_and_limits(storage):
    items = news(("A", "One"), ("B", "Two"))
    llm = FakeLLM(scores={"One": 3, "Two": 1})  # B has weight 1.5 -> 2
    room, _, publisher = make_room(storage, items, llm, autopilot={"enabled": True, "hours": "", "every_minutes": 30},
                                   review={"enabled": False})
    for i in items:
        storage.add_item(i)
    run(room.triage())
    assert run(room.autopilot_tick()).title == "One"
    assert run(room.autopilot_tick()) is None  # too soon
    storage.set("autopilot_last", "0")
    assert run(room.autopilot_tick()).title == "Two"
    assert len(publisher.posts) == 2


def test_pause_stops_everything(storage):
    room, notifier, _ = make_room(storage, news(("A", "Story")), FakeLLM(scores={"Story": 3}))
    storage.set("paused", "1")
    run(room.cycle())
    assert not notifier.cards and not storage.items("new")


def test_llm_failure_keeps_items_queued(storage):
    class Broken:
        async def complete_json(self, system, user):
            from newsroom.llm import LLMError
            raise LLMError("down")

    room, notifier, _ = make_room(storage, news(("A", "Story")), Broken())
    run(room.cycle())
    assert len(storage.items("new")) == 1 and not notifier.cards
