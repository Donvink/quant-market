from sqlalchemy import Column, Integer, String, Float, DateTime, Text, JSON, Boolean
from sqlalchemy.ext.declarative import declarative_base
from datetime import datetime

Base = declarative_base()


class RawItem(Base):
    __tablename__ = "raw_items"

    id = Column(Integer, primary_key=True)
    source = Column(String(100), nullable=False)
    source_type = Column(String(50), nullable=False)  # news, sec_filing, social, macro
    title = Column(String(500))
    content = Column(Text)
    url = Column(String(500))
    published_at = Column(DateTime)
    author = Column(String(200))
    tickers = Column(JSON, default=list)
    metadata = Column(JSON, default=dict)
    content_hash = Column(String(64), unique=True, nullable=False)
    fetched_at = Column(DateTime, default=datetime.utcnow)
    processed = Column(Boolean, default=False)


class ProcessedItem(Base):
    __tablename__ = "processed_items"

    id = Column(Integer, primary_key=True)
    raw_id = Column(Integer, nullable=False)
    sentiment_score = Column(Float)
    sentiment_label = Column(String(20))  # positive, negative, neutral
    entities = Column(JSON, default=list)  # list of {"text": "", "label": ""}
    cleaned_content = Column(Text)
    processed_at = Column(DateTime, default=datetime.utcnow)