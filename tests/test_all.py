import pytest
import sys
from pathlib import Path

# 添加技能脚本路径
sys.path.append(str(Path(__file__).parent.parent / "skills" / "marketsense" / "scripts"))

from core.config import load_config


def test_config_load():
    config = load_config()
    assert config.data_dir is not None
    assert config.crawlers.interval_minutes > 0


def test_rss_crawler():
    from crawlers.rss_crawler import RSSCrawler
    crawler = RSSCrawler()
    assert crawler.name == "rss"