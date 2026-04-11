"""
scrapers/sec_edgar.py
──────────────────────
Fetches SEC EDGAR filings via the official EDGAR Full-Text Search API
and the /submissions/ endpoint.

Key Design Decisions
────────────────────
1. Uses only official SEC APIs (no scraping of HTML pages).
2. Respects SEC rate limit (≤10 req/sec) via a token-bucket limiter.
3. Idempotent: skips filings already in the DB (by accession_no).
4. Automatic retry with exponential back-off on transient errors.
5. Extracts plain-text summaries from primary documents for NLP downstream.

SEC API Reference
─────────────────
  Full-text search  : https://efts.sec.gov/LATEST/search-index?q=...&dateRange=custom&...
  Submissions       : https://data.sec.gov/submissions/CIK{10-digit}.json
  Company facts     : https://data.sec.gov/api/xbrl/companyfacts/CIK{10-digit}.json
  Filing documents  : https://www.sec.gov/Archives/edgar/full-index/...
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Iterator, Optional
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup
from tenacity import retry, stop_after_attempt, wait_exponential

from config.loader import settings
from storage.db_manager import db
from utils.logger import get_logger

log = get_logger(__name__)

# ── Constants ────────────────────────────────────────────────────────────────

EDGAR_SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"
EDGAR_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
EDGAR_COMPANY_TICKERS = "https://www.sec.gov/files/company_tickers.json"
EDGAR_ARCHIVE_BASE = "https://www.sec.gov/Archives/edgar/data"

# 8-K item numbers → human-readable event descriptions
ITEM_DESCRIPTIONS: dict[str, str] = {
    "1.01": "Entry into a Material Definitive Agreement",
    "1.02": "Termination of a Material Definitive Agreement",
    "1.03": "Bankruptcy or Receivership",
    "2.01": "Completion of Acquisition or Disposition of Assets",
    "2.02": "Results of Operations and Financial Condition (Earnings)",
    "2.03": "Creation of a Direct Financial Obligation",
    "2.04": "Triggering Events Affecting Repayment of Securities",
    "2.05": "Costs Associated with Exit or Disposal Activities",
    "2.06": "Material Impairments",
    "3.01": "Notice of Delisting or Failure to Satisfy Listing Rule",
    "3.02": "Unregistered Sales of Equity Securities",
    "3.03": "Material Modification to Rights of Security Holders",
    "4.01": "Changes in Registrant's Certifying Accountant",
    "4.02": "Non-Reliance on Previously Issued Financial Statements",
    "5.01": "Changes in Control of Registrant",
    "5.02": "Departure of Directors or Principal Officers",  # CEO/CFO changes
    "5.03": "Amendments to Articles of Incorporation or Bylaws",
    "5.04": "Temporary Suspension of Trading Under Registrant's Plans",
    "5.05": "Amendments to the Registrant's Code of Ethics",
    "5.06": "Change in Shell Company Status",
    "5.07": "Submission of Matters to a Vote of Security Holders",
    "5.08": "Shareholder Nominations",
    "6.01": "ABS Informational and Computational Material",
    "7.01": "Regulation FD Disclosure",
    "8.01": "Other Events",
    "9.01": "Financial Statements and Exhibits",
}


# ── Rate Limiter ─────────────────────────────────────────────────────────────

class _RateLimiter:
    """Simple token-bucket rate limiter."""
    def __init__(self, calls_per_second: float):
        self._min_interval = 1.0 / calls_per_second
        self._last_call = 0.0

    def wait(self):
        elapsed = time.monotonic() - self._last_call
        sleep_for = self._min_interval - elapsed
        if sleep_for > 0:
            time.sleep(sleep_for)
        self._last_call = time.monotonic()


# ── SEC EDGAR Scraper ─────────────────────────────────────────────────────────

class SECEdgarScraper:
    """
    Fetches SEC filings and stores them in the local SQLite database.

    Quick start
    ───────────
    scraper = SECEdgarScraper()
    scraper.sync_company_tickers()          # populate companies table
    new_count = scraper.scrape_recent()     # fetch latest filings
    """

    def __init__(self):
        cfg = settings.sec_edgar
        self._session = self._build_session(cfg.user_agent)
        self._limiter = _RateLimiter(cfg.rate_limit_per_second)
        self._form_types: list[str] = cfg.form_types
        self._lookback_days: int = cfg.initial_lookback_days

    # ── Session ──────────────────────────────────────────────────────────────

    @staticmethod
    def _build_session(user_agent: str) -> requests.Session:
        session = requests.Session()
        # SEC requires a non-generic User-Agent or requests will be rejected
        session.headers.update({
            "User-Agent": user_agent or "MarketNews Bot contact@example.com",
            "Accept-Encoding": "gzip, deflate",
            "Accept": "application/json",
        })
        return session

    # ── HTTP helpers ─────────────────────────────────────────────────────────

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    def _get(self, url: str, params: dict | None = None) -> requests.Response:
        self._limiter.wait()
        resp = self._session.get(url, params=params, timeout=30)
        resp.raise_for_status()
        return resp

    def _get_json(self, url: str, params: dict | None = None) -> dict:
        return self._get(url, params).json()

    # ── Company Ticker Sync ───────────────────────────────────────────────────

    def sync_company_tickers(self) -> int:
        """
        Download the full SEC company→ticker mapping and populate the
        companies table. Returns number of companies upserted.

        This is the authoritative mapping between CIK and ticker.
        Should be run once initially, then weekly to catch new listings.
        """
        log.info("Syncing company tickers from SEC...")
        data = self._get_json(EDGAR_COMPANY_TICKERS)

        count = 0
        for item in data.values():
            cik = str(item.get("cik_str", "")).zfill(10)
            ticker = item.get("ticker", "")
            name = item.get("title", "")
            if cik and name:
                db.upsert_company(cik=cik, ticker=ticker, name=name)
                count += 1

        log.info(f"Synced {count} companies.")
        return count

    # ── Filing Search ─────────────────────────────────────────────────────────

    def _date_range(self) -> tuple[str, str]:
        """
        Returns (start_date, end_date) for the search window.
        On first run: last N days.
        On subsequent runs: from last stored filing forward.
        """
        end = datetime.now(timezone.utc)
        last = db.get_latest_filing_time()

        if last:
            # Parse stored ISO string and add a 1-minute overlap to avoid gaps
            try:
                start = datetime.fromisoformat(last.replace("Z", "+00:00")) - timedelta(minutes=1)
            except ValueError:
                start = end - timedelta(days=1)
        else:
            start = end - timedelta(days=self._lookback_days)

        fmt = "%Y-%m-%d"
        return start.strftime(fmt), end.strftime(fmt)

    def search_filings(
        self,
        form_type: str,
        start_date: str,
        end_date: str,
        hits_per_page: int = 40,
    ) -> Iterator[dict]:
        """
        Generator that yields raw filing metadata dicts from EDGAR search.

        Handles pagination automatically.
        """
        params = {
            "q": f'"{form_type}"',
            "dateRange": "custom",
            "startdt": start_date,
            "enddt": end_date,
            "forms": form_type,
            "_source": "period_of_report,file_date,entity_name,file_num,"
                       "period_of_report,biz_location,inc_states,form_type,"
                       "entity_id,file_num,period_of_report",
            "hits.hits.total.value": "true",
            "hits.hits._source.period_of_report": "true",
        }

        # Use the EDGAR full-text search endpoint
        search_url = "https://efts.sec.gov/LATEST/search-index"
        from_offset = 0

        while True:
            params["from"] = from_offset
            params["hits.hits._source"] = "true"

            try:
                data = self._get_json(search_url, params)
            except Exception as e:
                log.error(f"Search request failed for {form_type}: {e}")
                break

            hits = data.get("hits", {}).get("hits", [])
            if not hits:
                break

            for hit in hits:
                source = hit.get("_source", {})
                yield {
                    "id": hit.get("_id", ""),
                    "accession_no": hit.get("_id", ""),
                    "entity_name": source.get("entity_name", ""),
                    "file_date": source.get("file_date", ""),
                    "form_type": source.get("form_type", form_type),
                    "period_of_report": source.get("period_of_report", ""),
                    "entity_id": source.get("entity_id", ""),
                }

            total = data.get("hits", {}).get("total", {}).get("value", 0)
            from_offset += len(hits)
            if from_offset >= total:
                break

    # ── Submissions endpoint (by CIK) ─────────────────────────────────────────

    def get_company_submissions(self, cik: str) -> dict:
        """Fetch recent filings for a specific company via CIK."""
        padded = str(cik).zfill(10)
        url = EDGAR_SUBMISSIONS_URL.format(cik=padded)
        return self._get_json(url)

    def get_recent_filings_by_cik(
        self,
        cik: str,
        form_types: list[str] | None = None,
        limit: int = 20,
    ) -> list[dict]:
        """
        Return recent filings for a company by CIK, filtered by form type.
        Useful for targeted per-company polling.
        """
        form_types = form_types or self._form_types
        data = self.get_company_submissions(cik)
        recent = data.get("filings", {}).get("recent", {})

        accessions = recent.get("accessionNumber", [])
        forms = recent.get("form", [])
        dates = recent.get("filingDate", [])
        periods = recent.get("reportDate", [])
        docs = recent.get("primaryDocument", [])

        results = []
        for acc, form, date, period, doc in zip(accessions, forms, dates, periods, docs):
            if form not in form_types:
                continue
            # Reconstruct filing URL
            acc_clean = acc.replace("-", "")
            cik_clean = str(cik).lstrip("0")
            filing_url = f"https://www.sec.gov/Archives/edgar/data/{cik_clean}/{acc_clean}/{doc}"
            results.append({
                "accession_no": acc,
                "form_type": form,
                "filed_at": date,
                "period_of_report": period,
                "document_url": filing_url,
                "cik": str(cik).zfill(10),
            })
            if len(results) >= limit:
                break

        return results

    # ── Document Text Extraction ──────────────────────────────────────────────

    def extract_text(self, url: str, max_chars: int = 3000) -> str:
        """
        Fetch an HTML or text filing document and return plain-text excerpt.
        Strips boilerplate, keeps meaningful content for NLP.
        """
        try:
            resp = self._get(url)
            content_type = resp.headers.get("content-type", "")

            if "html" in content_type:
                soup = BeautifulSoup(resp.text, "lxml")
                # Remove script/style noise
                for tag in soup(["script", "style", "meta", "link"]):
                    tag.decompose()
                text = soup.get_text(separator=" ", strip=True)
            else:
                text = resp.text

            # Collapse whitespace
            text = re.sub(r"\s+", " ", text).strip()
            return text[:max_chars]

        except Exception as e:
            log.warning(f"Text extraction failed for {url}: {e}")
            return ""

    # ── Main Scrape Entry Point ───────────────────────────────────────────────

    def scrape_recent(self, fetch_text: bool = True) -> dict[str, int]:
        """
        Fetch all new filings since the last run and persist them.

        Returns
        ───────
        {
            "found": total filings found across all form types,
            "new":   filings newly inserted into DB,
            "skipped": duplicates skipped,
            "errors": fetch errors,
        }
        """
        log_id = db.log_scrape_start("sec_edgar")
        start_date, end_date = self._date_range()

        log.info(f"SEC EDGAR scrape: {start_date} → {end_date}, forms={self._form_types}")

        stats = {"found": 0, "new": 0, "skipped": 0, "errors": 0}

        for form_type in self._form_types:
            log.info(f"  Searching {form_type}...")
            try:
                for raw in self.search_filings(form_type, start_date, end_date):
                    stats["found"] += 1
                    acc_no = raw.get("accession_no", "")

                    if not acc_no or db.filing_exists(acc_no):
                        stats["skipped"] += 1
                        continue

                    # Build filing record
                    cik = str(raw.get("entity_id", "")).zfill(10)
                    filed_at = raw.get("file_date", "")
                    company_name = raw.get("entity_name", "")

                    # Look up ticker from companies table
                    ticker = ""
                    if cik:
                        row = db.get_company_by_ticker("")  # placeholder
                        # Direct CIK lookup
                        with db.conn() as c:
                            r = c.execute(
                                "SELECT ticker FROM companies WHERE cik=?", (cik,)
                            ).fetchone()
                            if r:
                                ticker = r["ticker"]

                    # Build document URL from accession number
                    acc_clean = acc_no.replace("-", "")
                    cik_clean = cik.lstrip("0") or cik
                    filing_url = (
                        f"https://www.sec.gov/cgi-bin/browse-edgar?"
                        f"action=getcompany&CIK={cik_clean}&type={form_type}"
                    )
                    # Primary document URL (index page)
                    index_url = (
                        f"https://www.sec.gov/Archives/edgar/data/"
                        f"{cik_clean}/{acc_clean}/{acc_no}-index.htm"
                    )

                    # Optionally fetch and extract text
                    summary_text = ""
                    if fetch_text and index_url:
                        summary_text = self.extract_text(index_url, max_chars=2000)

                    filing_id = db.insert_filing(
                        accession_no=acc_no,
                        cik=cik,
                        ticker=ticker,
                        company_name=company_name,
                        form_type=form_type,
                        filed_at=filed_at + "T00:00:00Z" if "T" not in filed_at else filed_at,
                        period_of_report=raw.get("period_of_report", ""),
                        filing_url=filing_url,
                        document_url=index_url,
                        summary_text=summary_text,
                    )

                    if filing_id:
                        stats["new"] += 1
                        log.debug(f"    ✓ {form_type} | {company_name} | {filed_at}")
                    else:
                        stats["skipped"] += 1

            except Exception as e:
                stats["errors"] += 1
                log.error(f"  Error scraping {form_type}: {e}", exc_info=True)

        status = "success" if stats["errors"] == 0 else "partial"
        db.log_scrape_finish(
            log_id,
            status=status,
            filings_found=stats["found"],
            filings_new=stats["new"],
            error_msg="" if stats["errors"] == 0 else f"{stats['errors']} form type errors",
            details=json.dumps(stats),
        )

        log.info(
            f"Scrape complete. Found={stats['found']}, New={stats['new']}, "
            f"Skipped={stats['skipped']}, Errors={stats['errors']}"
        )
        return stats

    # ── Convenience: scrape specific tickers ─────────────────────────────────

    def scrape_tickers(self, tickers: list[str], fetch_text: bool = True) -> dict[str, int]:
        """
        Targeted scrape: fetch recent filings only for the given tickers.
        Useful for tracking a specific watchlist (e.g. your quant-trade universe).
        """
        stats = {"found": 0, "new": 0, "skipped": 0, "errors": 0}

        for ticker in tickers:
            with db.conn() as c:
                row = c.execute(
                    "SELECT cik FROM companies WHERE ticker=?", (ticker.upper(),)
                ).fetchone()

            if not row:
                log.warning(f"No CIK found for ticker {ticker}. Run sync_company_tickers() first.")
                continue

            cik = row["cik"]
            log.info(f"Scraping {ticker} (CIK={cik})...")

            try:
                filings = self.get_recent_filings_by_cik(cik, limit=50)
                for f in filings:
                    stats["found"] += 1
                    if db.filing_exists(f["accession_no"]):
                        stats["skipped"] += 1
                        continue

                    summary_text = ""
                    if fetch_text and f.get("document_url"):
                        summary_text = self.extract_text(f["document_url"], max_chars=2000)

                    filing_id = db.insert_filing(
                        accession_no=f["accession_no"],
                        cik=f["cik"],
                        ticker=ticker.upper(),
                        form_type=f["form_type"],
                        filed_at=f["filed_at"] + "T00:00:00Z" if "T" not in f["filed_at"] else f["filed_at"],
                        period_of_report=f.get("period_of_report", ""),
                        filing_url=f.get("document_url", ""),
                        document_url=f.get("document_url", ""),
                        summary_text=summary_text,
                    )
                    if filing_id:
                        stats["new"] += 1
                    else:
                        stats["skipped"] += 1

            except Exception as e:
                stats["errors"] += 1
                log.error(f"Error scraping {ticker}: {e}", exc_info=True)

        return stats
