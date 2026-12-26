import unittest
from unittest.mock import patch

from scripts.pipeline.public_trend_intelligence import (
    GOOGLE_TRENDS_HOST,
    PublicTrendError,
    compact_public_trend_context,
    fetch_public_trends,
    parse_google_trends_rss,
)


RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0">
  <channel><title>Daily Search Trends</title>
    <item>
      <title>motor listrik</title><pubDate>Sat, 26 Dec 2026 10:00:00 GMT</pubDate>
      <ht:approx_traffic>5000+</ht:approx_traffic>
      <ht:news_item><ht:news_item_title>Contoh berita</ht:news_item_title>
        <ht:news_item_url>https://example.com/news</ht:news_item_url>
        <ht:news_item_source>Example</ht:news_item_source></ht:news_item>
    </item>
  </channel>
</rss>"""


class FakeResponse:
    def __init__(self, body, url="https://trends.google.com/trending/rss?geo=ID"):
        self.body = body
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def geturl(self):
        return self.url

    def read(self, _limit):
        return self.body


class PublicTrendIntelligenceTests(unittest.TestCase):
    def test_parses_public_rss_and_preserves_provenance(self):
        result = parse_google_trends_rss(RSS, fetched_at="2026-12-27T00:00:00+00:00")
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["country"], "ID")
        self.assertEqual(result["trends"][0]["topic"], "motor listrik")
        self.assertEqual(result["trends"][0]["approximate_search_traffic"], "5000+")
        self.assertEqual(result["trends"][0]["news_references"][0]["url"], "https://example.com/news")
        self.assertFalse(result["posting_authorized"])

    def test_rejects_xml_doctype_and_malformed_feed(self):
        with self.assertRaises(PublicTrendError):
            parse_google_trends_rss(b'<!DOCTYPE rss [<!ENTITY x "boom">]><rss/>')
        with self.assertRaises(PublicTrendError):
            parse_google_trends_rss(b"<html>not rss</html>")

    def test_bounds_feed_size_and_news_urls(self):
        oversized = b"<rss>" + b"x" * 1_000_001
        with self.assertRaises(PublicTrendError):
            parse_google_trends_rss(oversized)
        bad_news = RSS.replace(b"https://example.com/news", b"http://example.com/news")
        parsed = parse_google_trends_rss(bad_news)
        self.assertEqual(parsed["trends"][0]["news_references"], [])

    def test_compact_context_is_bounded_and_advisory(self):
        parsed = parse_google_trends_rss(RSS)
        compact = compact_public_trend_context(parsed)
        self.assertTrue(compact["advisory_only"])
        self.assertFalse(compact["harp_override_authorized"])
        self.assertIn("TikTok Creative Center", compact["official_creative_references"][0]["name"])
        self.assertNotIn("execution_authorized", compact)

    def test_fetch_rejects_redirect_to_untrusted_host(self):
        with patch("scripts.pipeline.public_trend_intelligence.urllib.request.urlopen",
                   return_value=FakeResponse(RSS, "https://example.com/redirect")):
            with self.assertRaisesRegex(PublicTrendError, "host"):
                fetch_public_trends()

    def test_fetch_uses_public_google_trends_host(self):
        with patch("scripts.pipeline.public_trend_intelligence.urllib.request.urlopen",
                   return_value=FakeResponse(RSS)) as mocked:
            result = fetch_public_trends()
        self.assertEqual(result["status"], "available")
        self.assertEqual(mocked.call_args.kwargs["timeout"], 8)
        self.assertEqual(GOOGLE_TRENDS_HOST, "trends.google.com")


if __name__ == "__main__":
    unittest.main()
