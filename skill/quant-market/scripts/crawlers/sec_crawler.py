"""
SEC EDGAR 爬虫
获取 8-K, 10-Q, 13F-HR 等监管文件的最新提交记录
"""

import asyncio
from typing import List, Dict, Any
from datetime import datetime, timedelta
import logging

from sec_edgar_api import EdgarClient

from ..core.config import config
from ..core.base_crawler import BaseCrawler

logger = logging.getLogger(__name__)


class SECCrawler(BaseCrawler):
    name = "sec"

    def __init__(self, tickers: List[str] = None):
        super().__init__()
        # 使用配置中的 SEC User-Agent（SEC 强制要求）
        self.edgar = EdgarClient(user_agent=config.apis.sec_user_agent)
        # 默认跟踪的股票列表（可根据需要扩展）
        self.tickers = tickers or [
            "AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "TSLA",
            "JPM", "V", "WMT", "JNJ", "PG", "XOM"
        ]
        # 我们关心的表单类型
        self.form_types = ["8-K", "10-Q", "13F-HR"]
        # 只获取最近 N 天的数据
        self.days_back = 30

    async def fetch(self) -> List[Dict[str, Any]]:
        """异步抓取 SEC 数据（实际使用同步 API，用 asyncio.to_thread 包装）"""
        items = []
        cutoff_date = datetime.utcnow() - timedelta(days=self.days_back)

        for ticker in self.tickers:
            try:
                # 获取 CIK
                cik = await self._get_cik(ticker)
                if not cik:
                    logger.warning(f"Could not find CIK for ticker {ticker}")
                    continue

                # 获取提交历史（同步调用在线程中执行）
                submissions = await asyncio.to_thread(
                    self.edgar.get_submissions, cik=cik
                )
                filings = submissions.get("filings", {}).get("recent", {})
                
                forms = filings.get("form", [])
                dates = filings.get("filingDate", [])
                accessions = filings.get("accessionNumber", [])
                primary_docs = filings.get("primaryDocument", [])

                for i, form in enumerate(forms):
                    if form not in self.form_types:
                        continue
                    
                    filing_date_str = dates[i] if i < len(dates) else None
                    if not filing_date_str:
                        continue

                    try:
                        filing_date = datetime.strptime(filing_date_str, "%Y-%m-%d")
                    except ValueError:
                        continue

                    if filing_date < cutoff_date:
                        continue

                    accession = accessions[i] if i < len(accessions) else ""
                    primary_doc = primary_docs[i] if i < len(primary_docs) else ""

                    # 构建文档 URL
                    if cik and accession and primary_doc:
                        # 去掉 accession 中的连字符
                        acc_no_clean = accession.replace("-", "")
                        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc_no_clean}/{primary_doc}"
                    else:
                        url = ""

                    # 构建摘要内容
                    content = f"{ticker} filed Form {form} on {filing_date_str}. "
                    content += f"Accession: {accession}"

                    # 生成唯一哈希
                    content_hash = self._generate_hash(
                        f"{ticker}-{form}-{filing_date_str}",
                        content,
                        url
                    )

                    item = {
                        "source": "SEC EDGAR",
                        "source_type": "sec_filing",
                        "title": f"{ticker} - Form {form} ({filing_date_str})",
                        "content": content,
                        "url": url,
                        "published_at": filing_date,
                        "author": ticker,
                        "tickers": [ticker],
                        "metadata": {
                            "cik": cik,
                            "form": form,
                            "accession": accession,
                            "filing_date": filing_date_str,
                        },
                        "content_hash": content_hash,
                    }
                    items.append(item)

                logger.info(f"SEC: Fetched {len(items)} filings for {ticker}")

            except Exception as e:
                logger.error(f"Error fetching SEC data for {ticker}: {e}", exc_info=True)

        return items

    async def _get_cik(self, ticker: str) -> str:
        """获取公司的 CIK 代码（支持缓存）"""
        # 常见股票代码的 CIK 映射（作为后备）
        CIK_MAP = {
            "AAPL": "320193",
            "MSFT": "789019",
            "GOOGL": "1652044",
            "GOOG": "1652044",
            "AMZN": "1018724",
            "META": "1326801",
            "NVDA": "1045810",
            "TSLA": "1318605",
            "JPM": "19617",
            "V": "1403161",
            "WMT": "104169",
            "JNJ": "200406",
            "PG": "80424",
            "XOM": "34088",
        }

        try:
            # 尝试通过 ticker 查询 CIK
            submissions = await asyncio.to_thread(
                self.edgar.get_submissions, cik=ticker
            )
            cik = submissions.get("cik", "")
            if cik:
                return cik.lstrip("0")
        except Exception as e:
            logger.debug(f"CIK lookup via API failed for {ticker}: {e}")

        # 使用硬编码映射作为后备
        return CIK_MAP.get(ticker.upper(), "")