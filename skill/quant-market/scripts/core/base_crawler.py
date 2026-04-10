from abc import ABC, abstractmethod
from typing import List, Dict, Any
import hashlib
import logging


class BaseCrawler(ABC):
    """所有爬虫的基类"""
    name: str = "base"

    def __init__(self):
        self.log = logging.getLogger(f"crawler.{self.name}")

    @abstractmethod
    async def fetch(self) -> List[Dict[str, Any]]:
        """抓取数据，返回标准化字典列表"""
        pass

    @staticmethod
    def _generate_hash(*args) -> str:
        """生成唯一哈希（用于去重）"""
        combined = "".join(str(arg) for arg in args)
        return hashlib.md5(combined.encode()).hexdigest()