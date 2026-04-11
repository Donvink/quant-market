"""
storage/db_manager.py
─────────────────────
SQLite schema + all DB operations for market-news.

Tables
──────
  companies        – CIK → ticker / name mapping
  filings          – one row per SEC filing
  filing_items     – individual 8-K items within a filing
  news_sentiment   – FinBERT sentiment scores per filing
  scrape_log       – audit trail for every scrape run
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Generator, Optional

from config.loader import settings


# ── DDL ──────────────────────────────────────────────────────────────────────

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;        -- better concurrency
PRAGMA foreign_keys=ON;

-- ── companies ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS companies (
    cik         TEXT PRIMARY KEY,   -- SEC Central Index Key (zero-padded 10 digits)
    ticker      TEXT,               -- e.g. AAPL
    name        TEXT NOT NULL,
    sic         TEXT,               -- SIC industry code
    exchange    TEXT,               -- NASDAQ / NYSE / etc.
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_companies_ticker ON companies(ticker);

-- ── filings ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS filings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    accession_no    TEXT UNIQUE NOT NULL,   -- e.g. 0001234567-24-000001
    cik             TEXT NOT NULL,
    ticker          TEXT,
    company_name    TEXT,
    form_type       TEXT NOT NULL,          -- 8-K, 10-K, 10-Q, 4 ...
    filed_at        TEXT NOT NULL,          -- ISO-8601 datetime (UTC)
    period_of_report TEXT,                  -- fiscal period end date
    filing_url      TEXT,                   -- SEC EDGAR full-submission URL
    document_url    TEXT,                   -- primary document URL
    summary_text    TEXT,                   -- extracted plain-text excerpt
    raw_html        TEXT,                   -- stored only if keep_raw=True
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (cik) REFERENCES companies(cik)
);
CREATE INDEX IF NOT EXISTS idx_filings_cik       ON filings(cik);
CREATE INDEX IF NOT EXISTS idx_filings_ticker    ON filings(ticker);
CREATE INDEX IF NOT EXISTS idx_filings_form_type ON filings(form_type);
CREATE INDEX IF NOT EXISTS idx_filings_filed_at  ON filings(filed_at);

-- ── filing_items ─────────────────────────────────────────
-- 8-K filings can report multiple Item numbers (e.g. 2.02 + 9.01)
CREATE TABLE IF NOT EXISTS filing_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    filing_id   INTEGER NOT NULL,
    item_no     TEXT NOT NULL,          -- e.g. "2.02", "1.01"
    item_desc   TEXT,                   -- human-readable description
    FOREIGN KEY (filing_id) REFERENCES filings(id)
);
CREATE INDEX IF NOT EXISTS idx_filing_items_filing ON filing_items(filing_id);

-- ── news_sentiment ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS news_sentiment (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    filing_id       INTEGER NOT NULL UNIQUE,
    sentiment       TEXT NOT NULL,      -- positive | negative | neutral
    positive_score  REAL,
    negative_score  REAL,
    neutral_score   REAL,
    model_name      TEXT,
    analyzed_at     TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (filing_id) REFERENCES filings(id)
);

-- ── scrape_log ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS scrape_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source          TEXT NOT NULL,      -- "sec_edgar"
    started_at      TEXT NOT NULL,
    finished_at     TEXT,
    status          TEXT NOT NULL,      -- running | success | error
    filings_found   INTEGER DEFAULT 0,
    filings_new     INTEGER DEFAULT 0,
    error_msg       TEXT,
    details         TEXT                -- JSON blob for extra info
);
"""

# ── Connection Pool (thread-local) ────────────────────────────────────────────

_local = threading.local()


class DBManager:
    """
    Thread-safe SQLite manager.

    Usage
    ─────
    db = DBManager()

    with db.conn() as conn:
        rows = conn.execute("SELECT * FROM filings LIMIT 10").fetchall()
    """

    def __init__(self, db_path: Optional[Path] = None):
        self._db_path = db_path or settings.db_path
        self._init_db()

    # ── internal ─────────────────────────────────────────────────────────────

    def _get_conn(self) -> sqlite3.Connection:
        """Return a connection bound to this DBManager instance.
        
        Uses thread-local storage keyed by db_path so that different
        DBManager instances (e.g. separate in-memory DBs in tests) each
        get their own connection rather than sharing one per thread.
        """
        key = f"conn_{id(self)}"
        if not hasattr(_local, key) or getattr(_local, key) is None:
            conn = sqlite3.connect(
                str(self._db_path),
                detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row  # dict-like rows
            setattr(_local, key, conn)
        return getattr(_local, key)

    def _init_db(self):
        """Create tables if they don't exist."""
        conn = self._get_conn()
        conn.executescript(SCHEMA_SQL)
        conn.commit()

    # ── public API ───────────────────────────────────────────────────────────

    @contextmanager
    def conn(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager that auto-commits or rolls back."""
        connection = self._get_conn()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise

    # ── companies ────────────────────────────────────────────────────────────

    def upsert_company(self, cik: str, ticker: str, name: str,
                       sic: str = "", exchange: str = "") -> None:
        with self.conn() as c:
            c.execute("""
                INSERT INTO companies (cik, ticker, name, sic, exchange, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(cik) DO UPDATE SET
                    ticker     = excluded.ticker,
                    name       = excluded.name,
                    sic        = excluded.sic,
                    exchange   = excluded.exchange,
                    updated_at = excluded.updated_at
            """, (cik, ticker, name, sic, exchange, _now()))

    def get_company_by_ticker(self, ticker: str) -> Optional[sqlite3.Row]:
        with self.conn() as c:
            return c.execute(
                "SELECT * FROM companies WHERE ticker = ? LIMIT 1", (ticker,)
            ).fetchone()

    # ── filings ──────────────────────────────────────────────────────────────

    def insert_filing(self, **kwargs) -> Optional[int]:
        """
        Insert a filing row. Returns new row id, or None if already exists.

        Required kwargs: accession_no, cik, form_type, filed_at
        Optional kwargs: ticker, company_name, period_of_report,
                         filing_url, document_url, summary_text, raw_html
        """
        cols = list(kwargs.keys())
        placeholders = ", ".join(["?"] * len(cols))
        col_str = ", ".join(cols)
        values = [kwargs[c] for c in cols]

        with self.conn() as c:
            try:
                cur = c.execute(
                    f"INSERT INTO filings ({col_str}) VALUES ({placeholders})",
                    values,
                )
                return cur.lastrowid
            except sqlite3.IntegrityError:
                # accession_no already exists → duplicate
                return None

    def filing_exists(self, accession_no: str) -> bool:
        with self.conn() as c:
            row = c.execute(
                "SELECT 1 FROM filings WHERE accession_no = ?", (accession_no,)
            ).fetchone()
            return row is not None

    def get_latest_filing_time(self, source: str = "sec_edgar") -> Optional[str]:
        """Return the filed_at of the most recent filing from this source."""
        with self.conn() as c:
            row = c.execute(
                "SELECT MAX(filed_at) as max_t FROM filings"
            ).fetchone()
            return row["max_t"] if row else None

    def insert_filing_items(self, filing_id: int, items: list[dict]) -> None:
        with self.conn() as c:
            c.executemany(
                "INSERT INTO filing_items (filing_id, item_no, item_desc) VALUES (?,?,?)",
                [(filing_id, i["item_no"], i.get("item_desc", "")) for i in items],
            )

    def get_filings(
        self,
        ticker: str | None = None,
        form_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[sqlite3.Row]:
        clauses, params = [], []
        if ticker:
            clauses.append("ticker = ?"); params.append(ticker.upper())
        if form_type:
            clauses.append("form_type = ?"); params.append(form_type)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.conn() as c:
            return c.execute(
                f"SELECT * FROM filings {where} ORDER BY filed_at DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()

    def get_filing_by_id(self, filing_id: int) -> Optional[sqlite3.Row]:
        with self.conn() as c:
            return c.execute(
                "SELECT * FROM filings WHERE id = ?", (filing_id,)
            ).fetchone()

    # ── sentiment ────────────────────────────────────────────────────────────

    def upsert_sentiment(self, filing_id: int, sentiment: str,
                         pos: float, neg: float, neu: float,
                         model_name: str) -> None:
        with self.conn() as c:
            c.execute("""
                INSERT INTO news_sentiment
                    (filing_id, sentiment, positive_score, negative_score,
                     neutral_score, model_name, analyzed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(filing_id) DO UPDATE SET
                    sentiment      = excluded.sentiment,
                    positive_score = excluded.positive_score,
                    negative_score = excluded.negative_score,
                    neutral_score  = excluded.neutral_score,
                    model_name     = excluded.model_name,
                    analyzed_at    = excluded.analyzed_at
            """, (filing_id, sentiment, pos, neg, neu, model_name, _now()))

    def get_unanalyzed_filings(self, limit: int = 100) -> list[sqlite3.Row]:
        """Filings that have summary_text but no sentiment yet."""
        with self.conn() as c:
            return c.execute("""
                SELECT f.* FROM filings f
                LEFT JOIN news_sentiment ns ON ns.filing_id = f.id
                WHERE ns.id IS NULL
                  AND f.summary_text IS NOT NULL
                  AND f.summary_text != ''
                ORDER BY f.filed_at DESC
                LIMIT ?
            """, (limit,)).fetchall()

    # ── scrape log ───────────────────────────────────────────────────────────

    def log_scrape_start(self, source: str) -> int:
        with self.conn() as c:
            cur = c.execute(
                "INSERT INTO scrape_log (source, started_at, status) VALUES (?,?,?)",
                (source, _now(), "running"),
            )
            return cur.lastrowid

    def log_scrape_finish(self, log_id: int, status: str,
                          filings_found: int = 0, filings_new: int = 0,
                          error_msg: str = "", details: str = "") -> None:
        with self.conn() as c:
            c.execute("""
                UPDATE scrape_log
                SET finished_at=?, status=?, filings_found=?,
                    filings_new=?, error_msg=?, details=?
                WHERE id=?
            """, (_now(), status, filings_found, filings_new,
                  error_msg, details, log_id))

    def get_scrape_logs(self, limit: int = 20) -> list[sqlite3.Row]:
        with self.conn() as c:
            return c.execute(
                "SELECT * FROM scrape_log ORDER BY started_at DESC LIMIT ?",
                (limit,)
            ).fetchall()


# ── helpers ──────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


# Singleton
db = DBManager()
