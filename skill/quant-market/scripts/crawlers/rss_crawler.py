import asyncio
import feedparser
import httpx
from typing import List, Dict, Any
from datetime import datetime
import hashlib

from ..core.config import config
from ..core.base_crawler import BaseCrawler


class RSSCrawler(BaseCrawler):
    name = "rss"

    async def fetch(self) -> List[Dict[str, Any]]:
        items = []
        feeds = config.crawlers.rss_feeds
        max_items = config.crawlers.max_items_per_feed
        user_agent = config.crawlers.user_agent

        async with httpx.AsyncClient(timeout=30.0, headers={"User-Agent": user_agent}) as client:
            for feed_info in feeds:
                try:
                    response = await client.get(feed_info["url"])
                    feed = feedparser.parse(response.text)
                    for entry in feed.entries[:max_items]:
                        pub_date = self._parse_date(entry)

                        content_hash = hashlib.md5(
                            f"{entry.get('title', '')}{entry.get('summary', '')}{entry.get('link', '')}".encode()
                        ).hexdigest()

                        items.append({
                            "source": feed_info["name"],
                            "source_type": "news",
                            "title": entry.get("title", ""),
                            "content": entry.get("summary", ""),
                            "url": entry.get("link", ""),
                            "published_at": pub_date,
                            "author": entry.get("author"),
                            "tickers": [],
                            "metadata": {"feed_url": feed_info["url"]},
                            "content_hash": content_hash
                        })
                except Exception as e:
                    self.log.error(f"Error fetching {feed_info['name']}: {e}")
        return items

    def _parse_date(self, entry) -> datetime:
        parsed = entry.get("published_parsed") or entry.get("updated_parsed")
        if parsed:
            return datetime(*parsed[:6])
        return datetime.utcnow()