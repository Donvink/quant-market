"""
宏观经济数据爬虫
- Yahoo Finance: 获取市场指数数据（S&P 500, 国债收益率等）
- FRED: 获取经济指标（GDP, CPI, 失业率等）
"""

import asyncio
from typing import List, Dict, Any
from datetime import datetime, timedelta
import logging

import yfinance as yf
from fredapi import Fred

from ..core.config import config
from ..core.base_crawler import BaseCrawler

logger = logging.getLogger(__name__)


class MacroCrawler(BaseCrawler):
    name = "macro"

    def __init__(self):
        super().__init__()
        # 初始化 FRED 客户端
        self.fred = None
        if config.apis.fred_api_key:
            self.fred = Fred(api_key=config.apis.fred_api_key)

        # 关注的市场指标（Yahoo Finance tickers）
        self.market_tickers = [
            "^GSPC",   # S&P 500
            "^DJI",    # Dow Jones
            "^IXIC",   # NASDAQ
            "^TNX",    # 10-Year Treasury Yield
            "CL=F",    # Crude Oil
            "GC=F",    # Gold
            "EURUSD=X" # EUR/USD
        ]

        # FRED 系列（已在 config 中定义）
        self.fred_series = config.crawlers.fred_series

    async def fetch(self) -> List[Dict[str, Any]]:
        """异步抓取宏观数据"""
        items = []

        # Yahoo Finance 市场数据
        market_items = await self._fetch_market_data()
        items.extend(market_items)

        # FRED 经济数据
        if self.fred:
            fred_items = await self._fetch_fred_data()
            items.extend(fred_items)

        return items

    async def _fetch_market_data(self) -> List[Dict[str, Any]]:
        """获取最新市场指数数据"""
        items = []

        for ticker_symbol in self.market_tickers:
            try:
                ticker = yf.Ticker(ticker_symbol)
                # 获取最新一日数据
                hist = await asyncio.to_thread(
                    lambda: ticker.history(period="1d")
                )

                if hist.empty:
                    logger.warning(f"No data for {ticker_symbol}")
                    continue

                latest = hist.iloc[-1]
                close_price = latest["Close"]
                volume = latest.get("Volume", 0)

                # 获取前一天数据以计算变化
                hist_2d = await asyncio.to_thread(
                    lambda: ticker.history(period="2d")
                )
                if len(hist_2d) >= 2:
                    prev_close = hist_2d.iloc[-2]["Close"]
                    change = close_price - prev_close
                    change_pct = (change / prev_close) * 100
                else:
                    change = 0.0
                    change_pct = 0.0

                # 获取 ticker 名称
                info = await asyncio.to_thread(lambda: ticker.info)
                name = info.get("shortName", ticker_symbol)

                now = datetime.utcnow()
                content = f"{name} ({ticker_symbol}) closed at {close_price:.2f}. "
                content += f"Change: {change:+.2f} ({change_pct:+.2f}%)"

                content_hash = self._generate_hash(
                    f"{ticker_symbol}-{now.date()}",
                    content,
                    f"yahoo_finance_{ticker_symbol}"
                )

                item = {
                    "source": "Yahoo Finance",
                    "source_type": "macro",
                    "title": f"{name} ({ticker_symbol}) - {close_price:.2f}",
                    "content": content,
                    "url": f"https://finance.yahoo.com/quote/{ticker_symbol}",
                    "published_at": now,
                    "author": None,
                    "tickers": [ticker_symbol],
                    "metadata": {
                        "price": close_price,
                        "change": change,
                        "change_pct": change_pct,
                        "volume": volume,
                        "currency": info.get("currency", "USD"),
                    },
                    "content_hash": content_hash,
                }
                items.append(item)

                logger.info(f"Macro: Fetched data for {ticker_symbol}")

            except Exception as e:
                logger.error(f"Error fetching market data for {ticker_symbol}: {e}", exc_info=True)

        return items

    async def _fetch_fred_data(self) -> List[Dict[str, Any]]:
        """获取 FRED 经济指标最新值"""
        items = []

        for series_info in self.fred_series:
            series_id = series_info["id"]
            series_name = series_info.get("name", series_id)

            try:
                # 获取最近两个观测值以计算变化
                series = await asyncio.to_thread(
                    lambda: self.fred.get_series(series_id, sort_order='desc', limit=2)
                )

                if series.empty:
                    logger.warning(f"No data for FRED series {series_id}")
                    continue

                latest_value = series.iloc[0]
                if len(series) >= 2:
                    prev_value = series.iloc[1]
                    change = latest_value - prev_value
                    change_pct = (change / prev_value) * 100 if prev_value != 0 else 0.0
                else:
                    change = 0.0
                    change_pct = 0.0

                latest_date = series.index[0].to_pydatetime()
                units = await asyncio.to_thread(
                    lambda: self.fred.get_series_info(series_id).get("units_short", "")
                )

                content = f"{series_name} ({series_id}) value as of {latest_date.date()}: {latest_value:.2f} {units}. "
                content += f"Change from previous: {change:+.2f} ({change_pct:+.2f}%)"

                content_hash = self._generate_hash(
                    f"{series_id}-{latest_date.date()}",
                    content,
                    f"fred_{series_id}"
                )

                item = {
                    "source": "FRED",
                    "source_type": "macro",
                    "title": f"{series_name} ({series_id}): {latest_value:.2f}",
                    "content": content,
                    "url": f"https://fred.stlouisfed.org/series/{series_id}",
                    "published_at": latest_date,
                    "author": None,
                    "tickers": [],
                    "metadata": {
                        "series_id": series_id,
                        "value": latest_value,
                        "change": change,
                        "change_pct": change_pct,
                        "units": units,
                        "frequency": await asyncio.to_thread(
                            lambda: self.fred.get_series_info(series_id).get("frequency_short", "")
                        )
                    },
                    "content_hash": content_hash,
                }
                items.append(item)

                logger.info(f"Macro: Fetched FRED data for {series_id}")

            except Exception as e:
                logger.error(f"Error fetching FRED data for {series_id}: {e}", exc_info=True)

        return items