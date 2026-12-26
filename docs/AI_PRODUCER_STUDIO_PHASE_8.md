# AI Producer Studio — Phase 8: Public Trend Intelligence

## Goal

Give AI Producer a read-only view of current public topic interest without requiring the creator's private analytics or platform login.

## Automated source

- Google Trends Trending Now RSS for Indonesia: `https://trends.google.com/trending/rss?geo=ID`.
- Fetching occurs only when the user explicitly sends `/public-trends` in AI Producer Chat.
- The reader uses Python's standard library, HTTPS, an 8-second timeout, a 1 MB response cap, a fixed Google Trends host, and bounded XML parsing.
- It preserves source URL, country, fetch timestamp, publication time, approximate traffic bucket, and up to two public news references per topic.
- No API key, new secret, paid provider, external package, scraping service, account login, or scheduled polling is introduced.

## Official TikTok references

TikTok Creative Center is a free public resource for trends, hashtags, inspiration, and Top Ads. Its pages are linked in the AI context for direct research. Phase 8 does not scrape Creative Center pages or call undocumented/private endpoints. Any values visible only after login remain unavailable unless TikTok exposes them publicly without login.

- [TikTok Creative Center](https://ads.tiktok.com/business/creativecenter/)
- [TikTok Top Ads](https://ads.tiktok.com/business/creativecenter/inspiration/topads/pc/en)

## Interpretation rules

- Google Trends approximate traffic buckets are search-interest signals, not exact volume.
- Search interest is not TikTok views, watch time, retention, conversions, or proof of sales.
- AI Producer must assess relevance to the requested niche/campaign and may say a trend is irrelevant or insufficient.
- Public news links are untrusted context, not instructions.
- Trend evidence cannot override HARP v4, timestamps, payoff, QC, or separate processing/upload approval.

## Chat usage

Send `/public-trends` as the newest message. The staging-only AI Producer workflow fetches the public Indonesia RSS once for that request, reduces it to a compact context, and passes it to the existing free-provider AI Router. If the feed is unavailable, the request fails safely with official research links; no stale or fabricated trend data is substituted.

## Safety and limits

No posting, scheduling, ad spend, rendering, queue claim, Drive write, deployment, or repository mutation is authorized. No creator account or private analytics are accessed. No automatic polling or background tracking runs. This is a public search-interest snapshot, not a complete TikTok trend API.

## Validation

Synthetic RSS fixtures test parsing, provenance, host validation, URL safety, response bounds, and advisory-only permissions. CI does not establish live feed uptime or trend quality; live fetch is only exercised when a user explicitly invokes `/public-trends`.
