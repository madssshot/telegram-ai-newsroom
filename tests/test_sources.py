from newsroom.config import Source
from newsroom.sources import parse_feed

RSS = """<?xml version="1.0"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>
<item><title>First &amp; best</title><link>https://ex.com/1</link>
<description>&lt;p&gt;Hello &lt;b&gt;world&lt;/b&gt;&lt;/p&gt;</description>
<pubDate>Mon, 01 Jan 2024 10:00:00 GMT</pubDate>
<media:content url="https://ex.com/1.jpg" medium="image"/></item>
<item><title>No link</title></item>
<item><title>Second</title><link>https://ex.com/2</link>
<enclosure url="https://ex.com/2.png" type="image/png"/></item>
</channel></rss>"""


def test_parse_feed():
    items = parse_feed(Source(name="Ex", url="x"), RSS)
    assert [i.title for i in items] == ["First & best", "Second"]
    assert items[0].summary == "Hello world"
    assert items[0].image == "https://ex.com/1.jpg"
    assert items[0].published_at == 1704103200.0
    assert items[1].image == "https://ex.com/2.png"
