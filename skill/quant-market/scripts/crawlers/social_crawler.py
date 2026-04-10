"""
社交媒体爬虫
- Reddit: 获取指定子论坛的热门帖子
- X (Twitter): 搜索关键词并获取推文
"""

import asyncio
from typing import List, Dict, Any
from datetime import datetime, timedelta
import hashlib
import logging

import praw
import tweepy

from ..core.config import config
from ..core.base_crawler import BaseCrawler

logger = logging.getLogger(__name__)


class SocialCrawler(BaseCrawler):
    name = "social"

    def __init__(self):
        super().__init__()
        # 初始化 Reddit 客户端（如果提供了密钥）
        self.reddit = None
        if config.apis.reddit_client_id and config.apis.reddit_client_secret:
            self.reddit = praw.Reddit(
                client_id=config.apis.reddit_client_id,
                client_secret=config.apis.reddit_client_secret,
                user_agent=config.apis.reddit_user_agent,
            )

        # 初始化 X (Twitter) 客户端
        self.twitter_client = None
        if config.apis.x_bearer_token:
            self.twitter_client = tweepy.Client(
                bearer_token=config.apis.x_bearer_token,
                wait_on_rate_limit=True,
            )

        self.subreddits = config.crawlers.reddit_subreddits
        self.keywords = config.crawlers.x_keywords
        self.days_back = 7  # 获取最近 7 天的内容

    async def fetch(self) -> List[Dict[str, Any]]:
        """异步抓取社交媒体数据"""
        items = []

        # Reddit 抓取
        if self.reddit:
            reddit_items = await self._fetch_reddit()
            items.extend(reddit_items)

        # X 抓取
        if self.twitter_client:
            twitter_items = await self._fetch_twitter()
            items.extend(twitter_items)

        return items

    async def _fetch_reddit(self) -> List[Dict[str, Any]]:
        """抓取 Reddit 热门帖子"""
        items = []
        cutoff = datetime.utcnow() - timedelta(days=self.days_back)

        for sub_name in self.subreddits:
            try:
                subreddit = await asyncio.to_thread(
                    self.reddit.subreddit, sub_name
                )
                # 获取热门帖子（top of week）
                posts = await asyncio.to_thread(
                    lambda: list(subreddit.top(time_filter="week", limit=30))
                )

                for post in posts:
                    post_time = datetime.fromtimestamp(post.created_utc)
                    if post_time < cutoff:
                        continue

                    # 提取 ticker 提及（简单正则）
                    tickers = self._extract_tickers(post.title + " " + post.selftext)

                    # 内容
                    content = f"{post.title}\n{post.selftext[:500]}"

                    # 生成哈希
                    content_hash = self._generate_hash(
                        post.title, content, f"https://reddit.com{post.permalink}"
                    )

                    item = {
                        "source": f"Reddit r/{sub_name}",
                        "source_type": "social",
                        "title": post.title,
                        "content": content,
                        "url": f"https://reddit.com{post.permalink}",
                        "published_at": post_time,
                        "author": str(post.author) if post.author else None,
                        "tickers": tickers,
                        "metadata": {
                            "subreddit": sub_name,
                            "score": post.score,
                            "num_comments": post.num_comments,
                            "upvote_ratio": post.upvote_ratio,
                        },
                        "content_hash": content_hash,
                    }
                    items.append(item)

                logger.info(f"Social: Fetched {len(posts)} posts from r/{sub_name}")

            except Exception as e:
                logger.error(f"Error fetching Reddit r/{sub_name}: {e}", exc_info=True)

        return items

    async def _fetch_twitter(self) -> List[Dict[str, Any]]:
        """抓取 X (Twitter) 搜索结果"""
        items = []
        # 限制时间范围
        start_time = datetime.utcnow() - timedelta(days=self.days_back)

        for keyword in self.keywords:
            try:
                # 搜索最近推文（使用 tweepy 异步包装）
                query = f"{keyword} -is:retweet lang:en"
                tweets = await asyncio.to_thread(
                    lambda: self.twitter_client.search_recent_tweets(
                        query=query,
                        max_results=20,
                        start_time=start_time.isoformat() + "Z",
                        tweet_fields=["created_at", "public_metrics", "author_id"],
                    )
                )

                if not tweets.data:
                    continue

                for tweet in tweets.data:
                    tickers = self._extract_tickers(tweet.text)
                    content_hash = self._generate_hash(
                        tweet.text[:100], tweet.text, f"https://twitter.com/i/web/status/{tweet.id}"
                    )

                    item = {
                        "source": "X (Twitter)",
                        "source_type": "social",
                        "title": tweet.text[:100] + ("..." if len(tweet.text) > 100 else ""),
                        "content": tweet.text,
                        "url": f"https://twitter.com/i/web/status/{tweet.id}",
                        "published_at": tweet.created_at,
                        "author": tweet.author_id,
                        "tickers": tickers,
                        "metadata": {
                            "keyword": keyword,
                            "like_count": tweet.public_metrics.get("like_count", 0),
                            "retweet_count": tweet.public_metrics.get("retweet_count", 0),
                            "reply_count": tweet.public_metrics.get("reply_count", 0),
                        },
                        "content_hash": content_hash,
                    }
                    items.append(item)

                logger.info(f"Social: Fetched {len(tweets.data)} tweets for keyword '{keyword}'")

            except Exception as e:
                logger.error(f"Error fetching X for keyword '{keyword}': {e}", exc_info=True)

        return items

    def _extract_tickers(self, text: str) -> List[str]:
        """从文本中提取股票代码（$ 前缀）"""
        import re
        pattern = r'\$([A-Z]{1,5})\b'
        matches = re.findall(pattern, text)
        return list(set(matches))