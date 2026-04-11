"""
tests/test_sec_edgar.py
────────────────────────
Integration tests for the SEC EDGAR scraper.

Run with: pytest tests/ -v
"""

from __future__ import annotations

import sys
from pathlib import Path
import pytest

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


# ── DB Tests ──────────────────────────────────────────────────────────────────

class TestDBManager:
    def setup_method(self):
        """Use an in-memory SQLite DB for each test."""
        from storage.db_manager import DBManager
        self.db = DBManager(db_path=Path(":memory:"))

    def test_upsert_company(self):
        self.db.upsert_company("0000320193", "AAPL", "Apple Inc.", "3571", "NASDAQ")
        row = self.db.get_company_by_ticker("AAPL")
        assert row is not None
        assert row["ticker"] == "AAPL"
        assert row["name"] == "Apple Inc."

    def test_insert_filing(self):
        self.db.upsert_company("0000320193", "AAPL", "Apple Inc.")
        fid = self.db.insert_filing(
            accession_no="0000320193-24-000001",
            cik="0000320193",
            ticker="AAPL",
            form_type="8-K",
            filed_at="2024-01-15T00:00:00Z",
            company_name="Apple Inc.",
        )
        assert fid is not None
        assert isinstance(fid, int)

    def test_duplicate_filing_ignored(self):
        self.db.upsert_company("0000320193", "AAPL", "Apple Inc.")
        kwargs = dict(
            accession_no="0000320193-24-000002",
            cik="0000320193",
            form_type="10-K",
            filed_at="2024-01-15T00:00:00Z",
        )
        fid1 = self.db.insert_filing(**kwargs)
        fid2 = self.db.insert_filing(**kwargs)  # duplicate
        assert fid1 is not None
        assert fid2 is None  # should return None for duplicate

    def test_filing_exists(self):
        self.db.upsert_company("0000320193", "AAPL", "Apple Inc.")
        self.db.insert_filing(
            accession_no="0000320193-24-000003",
            cik="0000320193",
            form_type="4",
            filed_at="2024-01-16T00:00:00Z",
        )
        assert self.db.filing_exists("0000320193-24-000003") is True
        assert self.db.filing_exists("0000000000-00-000000") is False

    def test_sentiment_upsert(self):
        self.db.upsert_company("0000320193", "AAPL", "Apple Inc.")
        fid = self.db.insert_filing(
            accession_no="0000320193-24-000004",
            cik="0000320193",
            form_type="8-K",
            filed_at="2024-01-17T00:00:00Z",
            summary_text="Apple reported record earnings.",
        )
        self.db.upsert_sentiment(
            filing_id=fid,
            sentiment="positive",
            pos=0.95,
            neg=0.02,
            neu=0.03,
            model_name="ProsusAI/finbert",
        )
        with self.db.conn() as c:
            row = c.execute(
                "SELECT * FROM news_sentiment WHERE filing_id=?", (fid,)
            ).fetchone()
        assert row["sentiment"] == "positive"
        assert row["positive_score"] == pytest.approx(0.95)

    def test_get_unanalyzed_filings(self):
        self.db.upsert_company("0000320193", "AAPL", "Apple Inc.")
        # Filing WITH summary but WITHOUT sentiment → should appear
        fid = self.db.insert_filing(
            accession_no="0000320193-24-000005",
            cik="0000320193",
            form_type="8-K",
            filed_at="2024-01-18T00:00:00Z",
            summary_text="Apple reported record earnings.",
        )
        unanalyzed = self.db.get_unanalyzed_filings(limit=10)
        assert any(r["id"] == fid for r in unanalyzed)

    def test_scrape_log(self):
        log_id = self.db.log_scrape_start("sec_edgar")
        assert isinstance(log_id, int)
        self.db.log_scrape_finish(log_id, "success", filings_found=10, filings_new=5)
        logs = self.db.get_scrape_logs(limit=5)
        assert len(logs) >= 1
        assert logs[0]["status"] == "success"


# ── Scraper Unit Tests (no network) ──────────────────────────────────────────

class TestSECEdgarScraper:
    def setup_method(self):
        from scrapers.sec_edgar import SECEdgarScraper
        self.scraper = SECEdgarScraper()

    def test_date_range_first_run(self, monkeypatch):
        """When no filings exist, should return last N days."""
        # Inject an empty in-memory DB so get_latest_filing_time() returns None
        from storage.db_manager import DBManager
        from pathlib import Path
        empty_db = DBManager(db_path=Path(":memory:"))
        monkeypatch.setattr("scrapers.sec_edgar.db", empty_db)

        start, end = self.scraper._date_range()
        from datetime import datetime
        s = datetime.strptime(start, "%Y-%m-%d")
        e = datetime.strptime(end, "%Y-%m-%d")
        delta = (e - s).days
        assert 1 <= delta <= 35  # roughly initial_lookback_days

    def test_text_extraction_mock(self, monkeypatch):
        """Extract text without hitting network."""
        sample_html = "<html><body><p>Apple Inc. reported Q4 earnings of $1.50 per share.</p></body></html>"

        class _FakeResp:
            text = sample_html
            headers = {"content-type": "text/html"}
            def raise_for_status(self): pass

        monkeypatch.setattr(self.scraper, "_get", lambda url: _FakeResp())
        text = self.scraper.extract_text("https://fake.url/doc.htm", max_chars=500)
        assert "Apple" in text
        assert "earnings" in text


# ── Sentiment Tests ───────────────────────────────────────────────────────────

class TestSentimentAnalyzer:
    """
    These tests use the real FinBERT model.
    They are skipped if transformers/torch are not installed.
    """

    @pytest.fixture(autouse=True)
    def skip_if_no_torch(self):
        pytest.importorskip("transformers")
        pytest.importorskip("torch")

    def test_positive_sentiment(self):
        from nlp.sentiment import SentimentAnalyzer
        a = SentimentAnalyzer()
        result = a.analyze("The company reported record revenue, exceeding all analyst expectations.")
        assert result is not None
        assert result.label == "positive"
        assert result.positive > 0.5

    def test_negative_sentiment(self):
        from nlp.sentiment import SentimentAnalyzer
        a = SentimentAnalyzer()
        result = a.analyze("The company filed for bankruptcy after massive losses and debt default.")
        assert result is not None
        assert result.label == "negative"

    def test_empty_text(self):
        from nlp.sentiment import SentimentAnalyzer
        a = SentimentAnalyzer()
        result = a.analyze("")
        assert result is None

    def test_batch(self):
        from nlp.sentiment import SentimentAnalyzer
        a = SentimentAnalyzer()
        texts = [
            "Strong quarterly results beat expectations.",
            "CEO resigned amid accounting fraud investigation.",
        ]
        results = a.analyze_batch(texts)
        assert len(results) == 2
        assert results[0].label == "positive"
        assert results[1].label == "negative"
