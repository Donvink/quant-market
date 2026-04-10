from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from pathlib import Path

from ..core.config import config
from ..core.models import Base, RawItem, ProcessedItem


class DBClient:
    def __init__(self):
        if config.postgres.host and config.postgres.password:
            db_url = f"postgresql://{config.postgres.user}:{config.postgres.password}@{config.postgres.host}:{config.postgres.port}/{config.postgres.database}"
        else:
            data_dir = Path(config.data_dir)
            data_dir.mkdir(parents=True, exist_ok=True)
            db_path = data_dir / "db" / "marketsense.db"
            db_path.parent.mkdir(exist_ok=True)
            db_url = f"sqlite:///{db_path}"

        self.engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)

    def get_session(self) -> Session:
        return self.SessionLocal()

    def insert_raw_item(self, item: dict) -> bool:
        session = self.get_session()
        try:
            existing = session.query(RawItem).filter_by(content_hash=item["content_hash"]).first()
            if existing:
                return False
            raw = RawItem(**item)
            session.add(raw)
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()