#!/usr/bin/env python
import asyncio
import click
from pathlib import Path
import sys

# 添加技能脚本目录到路径
sys.path.insert(0, str(Path(__file__).parent))

from core.config import load_config
from crawlers.rss_crawler import RSSCrawler
from crawlers.sec_crawler import SECCrawler
from crawlers.social_crawler import SocialCrawler
from crawlers.macro_crawler import MacroCrawler
from processors.scheduler import start_scheduler
from storage.db_client import DBClient
from api.server import run_api


@click.group()
def cli():
    """MarketSense CLI"""
    pass


@cli.command()
@click.option("--source", type=click.Choice(["rss", "sec", "social", "macro", "all"]), default="all")
def crawl(source):
    """抓取数据"""
    db = DBClient()
    crawlers = []
    if source in ("rss", "all"):
        crawlers.append(RSSCrawler())
    if source in ("sec", "all"):
        crawlers.append(SECCrawler())
    if source in ("social", "all"):
        crawlers.append(SocialCrawler())
    if source in ("macro", "all"):
        crawlers.append(MacroCrawler())

    async def run():
        for crawler in crawlers:
            items = await crawler.fetch()
            for item in items:
                db.insert_raw_item(item)
            click.echo(f"{crawler.name}: fetched {len(items)} items")

    asyncio.run(run())


@cli.command()
def process():
    """运行 NLP 处理"""
    from processors.nlp_engine import NLPEngine
    from processors.deduplicator import Deduplicator

    db = DBClient()
    session = db.get_session()
    nlp = NLPEngine()
    dedup = Deduplicator()

    # 获取未处理的原始数据
    raw_items = session.query(RawItem).filter_by(processed=False).limit(100).all()
    for raw in raw_items:
        # 去重清洗
        cleaned = dedup.clean(raw.content)
        # 情感分析
        sentiment = nlp.analyze_sentiment(cleaned[:1000])
        # 实体识别
        entities = nlp.extract_entities(cleaned)
        # 存入 processed_items
        processed = ProcessedItem(
            raw_id=raw.id,
            sentiment_score=sentiment["score"],
            sentiment_label=sentiment["label"],
            entities=entities,
            cleaned_content=cleaned
        )
        session.add(processed)
        raw.processed = True
    session.commit()
    session.close()
    click.echo(f"Processed {len(raw_items)} items")


@cli.command()
@click.option("--host", default="127.0.0.1")
@click.option("--port", default=8000)
def api(host, port):
    """启动 REST API 服务"""
    run_api(host, port)


@cli.command()
def schedule():
    """启动定时调度器"""
    start_scheduler()
    click.echo("Scheduler started. Press Ctrl+C to exit.")
    import time
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    cli()