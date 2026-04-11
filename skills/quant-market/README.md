# 📡 quant-market

SEC EDGAR filings scraper + FinBERT sentiment pipeline for quantitative trading.

Part of the **TalonTrade** ecosystem alongside [quant-trade](https://github.com/Donvink/quant-trade).

---

## Architecture

```
skills/quant-market/
├── scrapers/
│   └── sec_edgar.py       # SEC EDGAR API client (8-K, 10-K, 10-Q, 4, SC 13G/D)
├── nlp/
│   └── sentiment.py       # FinBERT financial sentiment analyzer
├── storage/
│   └── db_manager.py      # SQLite schema + all DB operations
├── scheduler/
│   └── runner.py          # APScheduler: adaptive polling + daily jobs
├── api/
│   └── server.py          # FastAPI REST API
├── config/
│   ├── settings.yaml      # All configuration
│   └── loader.py          # Typed settings loader
├── utils/
│   └── logger.py          # Rich console + rotating file logger
├── tests/
│   └── test_sec_edgar.py  # pytest test suite
└── main.py                # CLI entry point
```

### Data Flow

```
SEC EDGAR API
     │
     ▼
sec_edgar.py ──► SQLite (filings table)
                      │
                      ▼
              sentiment.py (FinBERT)
                      │
                      ▼
              SQLite (news_sentiment table)
                      │
                      ▼
              FastAPI /sentiment/summary
                      │
                      ▼
         quant-trade (signal enrichment)
```

---

## Quick Start

### 1. Setup

```bash
git clone https://github.com/Donvink/quant-market.git
cd quant-market

conda create -n quant-market python=3.10 -y
conda activate quant-market

pip install -r requirements.txt
```

### 2. Configure

```bash
cp .env.example .env
# Edit .env: set your SEC_USER_AGENT (required by SEC)
# Format: "Your Name your@email.com"
```

### 3. First Run

```bash
# Step 1: Download SEC company→ticker mapping (~10k companies)
python main.py sync-tickers

# Step 2: Fetch last 30 days of filings (8-K, 10-K, 10-Q, insider trades...)
python main.py scrape

# Step 3: Run FinBERT sentiment on all fetched filings
python main.py analyze

# Check what's in the DB
python main.py status
```

### 4. Ongoing (pick one)

```bash
# Option A: Continuous scheduler (adaptive: 15min during market, 60min off-hours)
python main.py schedule

# Option B: Cron job (add to crontab)
# */15 9-16 * * 1-5  cd /path/to/quant-market && python main.py schedule --once
```

### 5. Query via API

```bash
python main.py api
# → http://localhost:8000/docs  (Swagger UI)
```

```bash
# Latest 8-K filings for NVDA
curl "http://localhost:8000/filings?ticker=NVDA&form_type=8-K"

# Sentiment summary for last 7 days
curl "http://localhost:8000/sentiment/summary?days=7"

# Sentiment for specific ticker
curl "http://localhost:8000/sentiment/summary?ticker=AAPL&days=30"
```

---

## SEC Form Types Tracked

| Form | Event |
|------|-------|
| 8-K  | Material events: earnings (2.02), M&A (2.01), CEO change (5.02), etc. |
| 10-K | Annual report |
| 10-Q | Quarterly report |
| 4    | Insider trading (buy/sell by executives) |
| SC 13G | Large passive shareholder (≥5%) disclosure |
| SC 13D | Activist investor (≥5%) disclosure |

### Key 8-K Items

| Item | Meaning |
|------|---------|
| 1.01 | Material agreement signed |
| 2.01 | Acquisition/divestiture completed |
| 2.02 | **Earnings release** ← highest trading signal |
| 5.02 | **CEO/CFO departure/appointment** |
| 5.01 | Change of control |
| 7.01 | Regulation FD (guidance, investor day) |

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/filings` | List filings (filter: ticker, form_type) |
| GET | `/filings/{id}` | Single filing detail |
| GET | `/filings/{id}/sentiment` | FinBERT sentiment for a filing |
| GET | `/sentiment/summary` | Aggregate sentiment by ticker |
| GET | `/companies/{ticker}` | Company info |
| GET | `/scrape/logs` | Audit log of scrape runs |
| POST | `/scrape/trigger` | Manually trigger scrape |
| GET | `/health` | Health check |

---

## Roadmap

- [x] SEC EDGAR scraper (8-K, 10-K, 10-Q, 4, 13G/D)
- [x] FinBERT sentiment analysis
- [x] FastAPI REST API
- [x] APScheduler (adaptive market-hours polling)
- [ ] RSS Feeds (Yahoo Finance, MarketWatch)
- [ ] Reddit scraper (r/wallstreetbets, r/stocks)
- [ ] Entity extraction (map news → ticker)
- [ ] RL training dataset export
- [ ] Integration with quant-trade signal pipeline

---

## Dependencies

| Package | Purpose |
|---------|---------|
| `requests` / `httpx` | HTTP client |
| `beautifulsoup4` + `lxml` | HTML parsing |
| `transformers` + `torch` | FinBERT inference |
| `fastapi` + `uvicorn` | REST API |
| `apscheduler` | Job scheduling |
| `tenacity` | Retry logic |
| `rich` | Pretty logging |
| `python-dotenv` | `.env` loading |

---

## License

Apache-2.0 — same as quant-trade.
