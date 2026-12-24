from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from scaner.core.config import settings


def make_engine():
    settings.validate()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    if settings.db_key:
        import sqlcipher3

        def creator():
            conn = sqlcipher3.connect(str(settings.db_path), check_same_thread=False)
            escaped = settings.db_key.replace("'", "''")
            conn.execute(f"PRAGMA key = '{escaped}'")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA foreign_keys = ON")
            return conn

        return create_engine("sqlite://", creator=creator)
    engine = create_engine(
        f"sqlite:///{settings.db_path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode = WAL")
        cur.execute("PRAGMA foreign_keys = ON")
        cur.close()

    return engine


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
