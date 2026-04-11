"""
main.py
────────
CLI entry point for market-news.

Commands
────────
  python main.py sync-tickers          # Download SEC company→ticker map
  python main.py scrape                # Fetch latest filings (all form types)
  python main.py scrape --tickers AAPL MSFT NVDA
  python main.py analyze               # Run FinBERT on pending filings
  python main.py schedule              # Start continuous scheduler
  python main.py schedule --once       # Run all jobs once (cron mode)
  python main.py api                   # Start FastAPI server
  python main.py status                # Print DB stats
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from utils.logger import get_logger
log = get_logger("main")


def cmd_sync_tickers(_args):
    from scrapers.sec_edgar import SECEdgarScraper
    scraper = SECEdgarScraper()
    n = scraper.sync_company_tickers()
    print(f"✓ Synced {n} companies.")


def cmd_scrape(args):
    from scrapers.sec_edgar import SECEdgarScraper
    scraper = SECEdgarScraper()
    if args.tickers:
        stats = scraper.scrape_tickers(args.tickers, fetch_text=not args.no_text)
    else:
        stats = scraper.scrape_recent(fetch_text=not args.no_text)
    print(f"✓ Scrape done: {stats}")


def cmd_analyze(_args):
    from nlp.sentiment import analyzer
    stats = analyzer.process_pending_filings(limit=500)
    print(f"✓ Sentiment analysis done: {stats}")


def cmd_schedule(args):
    from scheduler.runner import run_once, run_continuous
    if args.once:
        run_once()
    else:
        run_continuous()


def cmd_api(_args):
    import uvicorn
    from config.loader import settings
    uvicorn.run(
        "api.server:app",
        host=settings.api.get("host", "0.0.0.0"),
        port=int(settings.api.get("port", 8000)),
        reload=False,
    )


def cmd_status(_args):
    from storage.db_manager import db
    with db.conn() as c:
        companies = c.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
        filings   = c.execute("SELECT COUNT(*) FROM filings").fetchone()[0]
        with_sent = c.execute("SELECT COUNT(*) FROM news_sentiment").fetchone()[0]
        recent    = c.execute(
            "SELECT filed_at, ticker, form_type FROM filings ORDER BY filed_at DESC LIMIT 5"
        ).fetchall()
        logs      = c.execute(
            "SELECT source, status, filings_new, started_at FROM scrape_log ORDER BY started_at DESC LIMIT 3"
        ).fetchall()

    print("\n── market-news DB Status ──────────────────────────────")
    print(f"  Companies   : {companies:,}")
    print(f"  Filings     : {filings:,}")
    print(f"  With Sentiment: {with_sent:,}")
    print("\n  Recent filings:")
    for r in recent:
        print(f"    {r[0][:10]}  {r[1] or '?':6}  {r[2]}")
    print("\n  Recent scrape runs:")
    for r in logs:
        print(f"    {r[3][:16]}  {r[1]:8}  +{r[2]} new  [{r[0]}]")
    print()


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        prog="market-news",
        description="SEC EDGAR news scraper + FinBERT sentiment pipeline",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # sync-tickers
    sub.add_parser("sync-tickers", help="Download SEC company→ticker mapping")

    # scrape
    p_scrape = sub.add_parser("scrape", help="Fetch latest SEC filings")
    p_scrape.add_argument("--tickers", nargs="+", metavar="TICKER",
                          help="Scrape specific tickers only")
    p_scrape.add_argument("--no-text", action="store_true",
                          help="Skip document text extraction (faster)")

    # analyze
    sub.add_parser("analyze", help="Run FinBERT sentiment on pending filings")

    # schedule
    p_sched = sub.add_parser("schedule", help="Start continuous scheduler")
    p_sched.add_argument("--once", action="store_true",
                         help="Run all jobs once and exit")

    # api
    sub.add_parser("api", help="Start FastAPI server")

    # status
    sub.add_parser("status", help="Print database statistics")

    args = parser.parse_args()

    commands = {
        "sync-tickers": cmd_sync_tickers,
        "scrape":       cmd_scrape,
        "analyze":      cmd_analyze,
        "schedule":     cmd_schedule,
        "api":          cmd_api,
        "status":       cmd_status,
    }
    commands[args.command](args)


if __name__ == "__main__":
    main()
