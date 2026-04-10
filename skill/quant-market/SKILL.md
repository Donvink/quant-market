---
name: quant-market
description: Market intelligence skill that fetches news, SEC filings, social sentiment, and macro data, then analyzes with NLP.
triggers:
  - analyze market sentiment
  - get latest news
  - check SEC filings
  - macro data
instructions: |
  This skill provides financial market intelligence through a local API.
  Use the scripts to fetch and analyze data.

  Commands available via `python scripts/main.py`:
    - `crawl --source {rss|sec|social|macro|all}` : Fetch new data
    - `process` : Run NLP processing on unprocessed items
    - `search --query "text"` : Search indexed content
    - `api` : Start the REST API server

  The API exposes endpoints:
    - GET /news?limit=10
    - GET /sec/{ticker}
    - GET /sentiment?source=reddit
    - GET /macro/{series_id}
env:
  - MARKETSENSE_CONFIG: Path to config.yaml (defaults to skill directory)
tools:
  - python