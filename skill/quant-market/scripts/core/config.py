import os
import yaml
from pathlib import Path
from typing import Dict, Any, Optional
from pydantic import BaseModel


class PostgresConfig(BaseModel):
    host: str = "localhost"
    port: int = 5432
    user: str = "marketsense"
    password: str = ""
    database: str = "marketsense"


class RedisConfig(BaseModel):
    host: str = "localhost"
    port: int = 6379
    db: int = 0
    password: Optional[str] = None


class MeiliConfig(BaseModel):
    host: str = "http://localhost:7700"
    master_key: Optional[str] = None


class CrawlersConfig(BaseModel):
    interval_minutes: int = 15
    max_items_per_feed: int = 50
    user_agent: str = "MarketSense/1.0"
    rss_feeds: list = []
    reddit_subreddits: list = []
    x_keywords: list = []
    fred_series: list = []


class ApisConfig(BaseModel):
    sec_user_agent: str = ""
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    reddit_user_agent: str = ""
    x_bearer_token: str = ""
    fred_api_key: str = ""


class NLPConfig(BaseModel):
    sentiment_model: str = "ProsusAI/finbert"
    sentiment_threshold_positive: float = 0.05
    sentiment_threshold_negative: float = -0.05


class Config(BaseModel):
    data_dir: str = "./data/marketsense"
    postgres: PostgresConfig = PostgresConfig()
    redis: RedisConfig = RedisConfig()
    meilisearch: MeiliConfig = MeiliConfig()
    crawlers: CrawlersConfig = CrawlersConfig()
    apis: ApisConfig = ApisConfig()
    nlp: NLPConfig = NLPConfig()


def load_config(config_path: Optional[str] = None) -> Config:
    if config_path is None:
        # 默认从技能目录查找
        skill_dir = Path(__file__).parent.parent.parent
        config_path = skill_dir / "config.yaml"
    else:
        config_path = Path(config_path)

    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with open(config_path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)

    # 处理相对路径
    if 'data_dir' in data:
        data['data_dir'] = str(Path(data['data_dir']).resolve())

    return Config(**data)


# 全局配置实例
config = load_config()