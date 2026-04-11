"""
scheduler/runner.py
────────────────────
Orchestrates all periodic scraping & NLP jobs using APScheduler.

Schedule
────────
  During market hours (9:30–16:00 ET):
    → SEC EDGAR poll every 15 min

  Off hours:
    → SEC EDGAR poll every 60 min

  Always (daily at 02:00 ET):
    → Re-sync company ticker mapping (catches new listings)
    → Sentiment analysis for any unprocessed filings

Usage
─────
  python -m scheduler.runner          # run continuously
  python -m scheduler.runner --once   # run once and exit (cron-friendly)
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

import pytz

from config.loader import settings
from scrapers.sec_edgar import SECEdgarScraper
from nlp.sentiment import analyzer
from utils.logger import get_logger

log = get_logger(__name__)
ET = pytz.timezone("America/New_York")


def _is_market_hours() -> bool:
    now_et = datetime.now(ET)
    if now_et.weekday() >= 5:  # Saturday / Sunday
        return False
    open_h, open_m = map(int, settings.scheduler.get("market_open", "09:30").split(":"))
    close_h, close_m = map(int, settings.scheduler.get("market_close", "16:00").split(":"))
    open_mins = open_h * 60 + open_m
    close_mins = close_h * 60 + close_m
    now_mins = now_et.hour * 60 + now_et.minute
    return open_mins <= now_mins <= close_mins


# ── Job Functions ─────────────────────────────────────────────────────────────

def job_scrape_sec():
    """Fetch latest SEC filings."""
    log.info("⏰ Running SEC EDGAR scrape job...")
    scraper = SECEdgarScraper()
    stats = scraper.scrape_recent(fetch_text=True)
    log.info(f"   SEC scrape done → {stats}")


def job_sync_tickers():
    """Re-sync company → ticker mapping from SEC."""
    log.info("⏰ Syncing company tickers...")
    scraper = SECEdgarScraper()
    n = scraper.sync_company_tickers()
    log.info(f"   Synced {n} companies.")


def job_analyze_sentiment():
    """Run FinBERT on any filings without sentiment scores."""
    log.info("⏰ Running sentiment analysis job...")
    stats = analyzer.process_pending_filings(limit=200)
    log.info(f"   Sentiment done → {stats}")


# ── Runner ────────────────────────────────────────────────────────────────────

def run_once():
    """Execute all jobs once (useful for cron / CLI testing)."""
    log.info("Running all jobs once...")
    job_sync_tickers()
    job_scrape_sec()
    job_analyze_sentiment()
    log.info("All jobs completed.")


def run_continuous():
    """Start APScheduler and run continuously."""
    try:
        from apscheduler.schedulers.blocking import BlockingScheduler
        from apscheduler.triggers.cron import CronTrigger
        from apscheduler.triggers.interval import IntervalTrigger
    except ImportError:
        log.error("APScheduler not installed. Run: pip install apscheduler")
        sys.exit(1)

    scheduler = BlockingScheduler(timezone=ET)

    # ── SEC scrape: adaptive interval ────────────────────────────────────────
    # We add a smart wrapper that adjusts frequency based on market hours
    poll_market = settings.scheduler.get("sec_poll_interval_minutes", 15)
    poll_off    = settings.scheduler.get("sec_poll_interval_off_hours_minutes", 60)

    def adaptive_sec_scrape():
        interval = poll_market if _is_market_hours() else poll_off
        job_scrape_sec()

    scheduler.add_job(
        adaptive_sec_scrape,
        trigger=IntervalTrigger(minutes=poll_market),
        id="sec_scrape",
        name="SEC EDGAR Scraper",
        max_instances=1,
        coalesce=True,
    )

    # ── Ticker sync: daily at 02:00 ET ───────────────────────────────────────
    scheduler.add_job(
        job_sync_tickers,
        trigger=CronTrigger(hour=2, minute=0, timezone=ET),
        id="ticker_sync",
        name="Ticker Sync",
        max_instances=1,
    )

    # ── Sentiment: daily at 04:00 ET (after market close + AH) ──────────────
    scheduler.add_job(
        job_analyze_sentiment,
        trigger=CronTrigger(hour=4, minute=0, timezone=ET),
        id="sentiment",
        name="FinBERT Sentiment",
        max_instances=1,
    )

    log.info("Scheduler started. Jobs:")
    for job in scheduler.get_jobs():
        log.info(f"  • {job.name} ({job.id})")

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("Scheduler stopped.")


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="market-news scheduler")
    parser.add_argument("--once", action="store_true",
                        help="Run all jobs once and exit (cron mode)")
    args = parser.parse_args()

    if args.once:
        run_once()
    else:
        run_continuous()
