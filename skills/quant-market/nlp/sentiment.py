"""
nlp/sentiment.py
─────────────────
Financial sentiment analysis using FinBERT.

FinBERT is a BERT model pre-trained on financial news and fine-tuned for
sentiment classification. It outperforms general-purpose models on
financial text by a wide margin.

Labels: positive | negative | neutral
Model : ProsusAI/finbert (HuggingFace Hub)

Usage
─────
    analyzer = SentimentAnalyzer()
    result = analyzer.analyze("Apple beat earnings estimates by 15%")
    # → SentimentResult(label='positive', positive=0.97, negative=0.01, neutral=0.02)

    # Batch (efficient)
    results = analyzer.analyze_batch(["text1", "text2", ...])

    # Process all unanalyzed filings in DB
    analyzer.process_pending_filings()
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from config.loader import settings
from storage.db_manager import db
from utils.logger import get_logger

log = get_logger(__name__)


# ── Data Classes ──────────────────────────────────────────────────────────────

@dataclass
class SentimentResult:
    label: str          # positive | negative | neutral
    positive: float
    negative: float
    neutral: float
    model: str

    @property
    def score(self) -> float:
        """Signed score: positive → +1, negative → -1, weighted by confidence."""
        return self.positive - self.negative

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "positive": round(self.positive, 4),
            "negative": round(self.negative, 4),
            "neutral":  round(self.neutral, 4),
            "score":    round(self.score, 4),
            "model":    self.model,
        }


# ── Analyzer ─────────────────────────────────────────────────────────────────

class SentimentAnalyzer:
    """
    Lazy-loads FinBERT on first use to avoid slow startup.
    Thread-safe for read operations.
    """

    def __init__(self):
        self._pipeline = None
        self._model_name: str = settings.nlp.get("sentiment_model", "ProsusAI/finbert")
        self._device: str = settings.nlp.get("device", "cpu")
        self._max_length: int = settings.nlp.get("max_length", 512)
        self._batch_size: int = settings.nlp.get("batch_size", 16)

    def _load(self):
        """Load FinBERT pipeline (once)."""
        if self._pipeline is not None:
            return
        try:
            from transformers import pipeline
            log.info(f"Loading FinBERT model: {self._model_name} on {self._device}")
            self._pipeline = pipeline(
                task="text-classification",
                model=self._model_name,
                device=0 if self._device == "cuda" else -1,
                top_k=None,   # return all 3 labels
                truncation=True,
                max_length=self._max_length,
            )
            log.info("FinBERT loaded successfully.")
        except Exception as e:
            log.error(f"Failed to load FinBERT: {e}")
            raise

    @staticmethod
    def _clean(text: str) -> str:
        """Normalize text before feeding to the model."""
        text = re.sub(r"<[^>]+>", " ", text)       # strip HTML tags
        text = re.sub(r"\s+", " ", text).strip()
        return text[:2000]  # hard cap to stay within token budget

    def _parse_output(self, output: list[dict]) -> tuple[float, float, float]:
        """
        Parse pipeline output (list of {label, score} dicts) →
        (positive, negative, neutral) tuple.
        """
        scores = {d["label"].lower(): d["score"] for d in output}
        pos = scores.get("positive", 0.0)
        neg = scores.get("negative", 0.0)
        neu = scores.get("neutral", 0.0)
        return pos, neg, neu

    def analyze(self, text: str) -> Optional[SentimentResult]:
        """Analyze a single piece of text."""
        text = self._clean(text)
        if not text:
            return None
        self._load()
        try:
            outputs = self._pipeline([text])[0]
            pos, neg, neu = self._parse_output(outputs)
            label = max(["positive", "negative", "neutral"], key=lambda l: locals()[l[:3]])
            # Correct the label using actual scores
            label = "positive" if pos > neg and pos > neu else \
                    "negative" if neg > pos and neg > neu else "neutral"
            return SentimentResult(
                label=label,
                positive=pos,
                negative=neg,
                neutral=neu,
                model=self._model_name,
            )
        except Exception as e:
            log.error(f"Sentiment analysis failed: {e}")
            return None

    def analyze_batch(self, texts: list[str]) -> list[Optional[SentimentResult]]:
        """Efficiently analyze multiple texts in batches."""
        if not texts:
            return []
        self._load()
        cleaned = [self._clean(t) for t in texts]
        results: list[Optional[SentimentResult]] = []

        for i in range(0, len(cleaned), self._batch_size):
            batch = cleaned[i:i + self._batch_size]
            # Filter empties but track positions
            valid_idx = [j for j, t in enumerate(batch) if t]
            valid_texts = [batch[j] for j in valid_idx]

            batch_results = [None] * len(batch)
            if valid_texts:
                try:
                    outputs = self._pipeline(valid_texts)
                    for j, out in zip(valid_idx, outputs):
                        pos, neg, neu = self._parse_output(out)
                        label = ("positive" if pos > neg and pos > neu else
                                 "negative" if neg > pos and neg > neu else "neutral")
                        batch_results[j] = SentimentResult(
                            label=label, positive=pos, negative=neg,
                            neutral=neu, model=self._model_name
                        )
                except Exception as e:
                    log.error(f"Batch sentiment error: {e}")

            results.extend(batch_results)

        return results

    # ── DB Integration ────────────────────────────────────────────────────────

    def process_pending_filings(self, limit: int = 100) -> dict[str, int]:
        """
        Pull unanalyzed filings from DB, run FinBERT, store results.

        Returns { "processed": N, "errors": M }
        """
        filings = db.get_unanalyzed_filings(limit=limit)
        if not filings:
            log.info("No pending filings to analyze.")
            return {"processed": 0, "errors": 0}

        log.info(f"Analyzing sentiment for {len(filings)} filings...")

        texts = [f["summary_text"] or "" for f in filings]
        results = self.analyze_batch(texts)

        stats = {"processed": 0, "errors": 0}
        for filing, result in zip(filings, results):
            if result is None:
                stats["errors"] += 1
                continue
            try:
                db.upsert_sentiment(
                    filing_id=filing["id"],
                    sentiment=result.label,
                    pos=result.positive,
                    neg=result.negative,
                    neu=result.neutral,
                    model_name=result.model,
                )
                stats["processed"] += 1
            except Exception as e:
                log.error(f"Failed to store sentiment for filing {filing['id']}: {e}")
                stats["errors"] += 1

        log.info(f"Sentiment analysis complete: {stats}")
        return stats


# Singleton
analyzer = SentimentAnalyzer()
