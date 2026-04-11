"""
api/server.py
──────────────
FastAPI REST API to query market-news data.

Endpoints
─────────
  GET /filings               – list filings (filter by ticker, form_type)
  GET /filings/{id}          – single filing detail
  GET /filings/{id}/sentiment – sentiment score for a filing
  GET /sentiment/summary      – aggregate sentiment by ticker
  GET /companies/{ticker}    – company info
  GET /scrape/logs           – recent scrape audit log
  POST /scrape/trigger        – manually trigger a scrape (dev/ops)
  GET /health                – health check

Usage
─────
  uvicorn api.server:app --reload --port 8000
  # or: python -m api.server
"""

from __future__ import annotations

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from config.loader import settings
from storage.db_manager import db
from utils.logger import get_logger

log = get_logger(__name__)

app = FastAPI(
    title="market-news API",
    description="SEC EDGAR filings + FinBERT sentiment data",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


# ── Response Models ───────────────────────────────────────────────────────────

class FilingOut(BaseModel):
    id: int
    accession_no: str
    cik: str | None
    ticker: str | None
    company_name: str | None
    form_type: str
    filed_at: str
    period_of_report: str | None
    filing_url: str | None
    document_url: str | None
    summary_text: str | None
    created_at: str | None

    class Config:
        from_attributes = True


class SentimentOut(BaseModel):
    filing_id: int
    sentiment: str
    positive_score: float | None
    negative_score: float | None
    neutral_score: float | None
    score: float | None         # computed: positive - negative
    model_name: str | None
    analyzed_at: str | None


class ScrapeLogOut(BaseModel):
    id: int
    source: str
    started_at: str
    finished_at: str | None
    status: str
    filings_found: int
    filings_new: int
    error_msg: str | None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _row_to_dict(row) -> dict:
    """sqlite3.Row → plain dict."""
    return dict(row) if row else {}


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok", "version": "0.1.0"}


@app.get("/filings", response_model=list[FilingOut])
def list_filings(
    ticker: str | None = Query(None, description="Filter by ticker symbol, e.g. AAPL"),
    form_type: str | None = Query(None, description="Filter by form type, e.g. 8-K"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    rows = db.get_filings(ticker=ticker, form_type=form_type, limit=limit, offset=offset)
    return [_row_to_dict(r) for r in rows]


@app.get("/filings/{filing_id}", response_model=FilingOut)
def get_filing(filing_id: int):
    row = db.get_filing_by_id(filing_id)
    if not row:
        raise HTTPException(status_code=404, detail="Filing not found")
    return _row_to_dict(row)


@app.get("/filings/{filing_id}/sentiment", response_model=SentimentOut)
def get_filing_sentiment(filing_id: int):
    with db.conn() as c:
        row = c.execute(
            "SELECT * FROM news_sentiment WHERE filing_id = ?", (filing_id,)
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Sentiment not found for this filing")
    d = _row_to_dict(row)
    pos = d.get("positive_score") or 0
    neg = d.get("negative_score") or 0
    d["score"] = round(pos - neg, 4)
    return d


@app.get("/sentiment/summary")
def sentiment_summary(
    ticker: str | None = Query(None),
    days: int = Query(7, ge=1, le=90, description="Look-back window in days"),
):
    """
    Aggregate sentiment for a ticker (or all tickers) over the last N days.
    Returns avg positive/negative/neutral scores and dominant sentiment.
    """
    ticker_clause = "AND f.ticker = :ticker" if ticker else ""
    with db.conn() as c:
        rows = c.execute(f"""
            SELECT
                f.ticker,
                COUNT(*) as filing_count,
                AVG(ns.positive_score) as avg_positive,
                AVG(ns.negative_score) as avg_negative,
                AVG(ns.neutral_score)  as avg_neutral,
                AVG(ns.positive_score - ns.negative_score) as avg_score
            FROM filings f
            JOIN news_sentiment ns ON ns.filing_id = f.id
            WHERE f.filed_at >= datetime('now', :days)
              {ticker_clause}
            GROUP BY f.ticker
            ORDER BY avg_score DESC
        """, {"days": f"-{days} days", "ticker": ticker}).fetchall()

    result = []
    for r in rows:
        d = _row_to_dict(r)
        avg_pos = d.get("avg_positive") or 0
        avg_neg = d.get("avg_negative") or 0
        avg_neu = d.get("avg_neutral") or 0
        d["dominant_sentiment"] = (
            "positive" if avg_pos > avg_neg and avg_pos > avg_neu else
            "negative" if avg_neg > avg_pos and avg_neg > avg_neu else
            "neutral"
        )
        result.append(d)

    return result


@app.get("/companies/{ticker}")
def get_company(ticker: str):
    with db.conn() as c:
        row = c.execute(
            "SELECT * FROM companies WHERE ticker = ?", (ticker.upper(),)
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Company not found")
    return _row_to_dict(row)


@app.get("/scrape/logs", response_model=list[ScrapeLogOut])
def scrape_logs(limit: int = Query(20, ge=1, le=100)):
    rows = db.get_scrape_logs(limit=limit)
    return [_row_to_dict(r) for r in rows]


@app.post("/scrape/trigger")
def trigger_scrape(
    tickers: list[str] | None = None,
    fetch_text: bool = True,
):
    """
    Manually trigger a scrape. Optionally pass a list of tickers
    for targeted scraping (otherwise scrapes all form types globally).
    """
    from scrapers.sec_edgar import SECEdgarScraper
    scraper = SECEdgarScraper()

    if tickers:
        stats = scraper.scrape_tickers(tickers, fetch_text=fetch_text)
    else:
        stats = scraper.scrape_recent(fetch_text=fetch_text)

    return {"status": "completed", "stats": stats}


# ── Entry Point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(
        "api.server:app",
        host=settings.api.get("host", "0.0.0.0"),
        port=int(settings.api.get("port", 8000)),
        reload=False,
        log_level="info",
    )
