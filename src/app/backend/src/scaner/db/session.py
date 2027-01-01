"""Database engine and session factory.

The engine is created on first use rather than on import. Resolves F-ARCH-002
(``engine = make_engine()`` ran at module import, so configuration errors
surfaced as import failures and migration/tooling ordering was fragile).

``engine`` and ``SessionLocal`` remain importable as module attributes through
PEP 562 ``__getattr__``, so existing call sites and the Alembic environment are
unchanged; they simply trigger creation at the moment they are first touched.
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from scaner.core.config import settings

_engine = None
_session_factory = None


def make_engine():
    settings.validate()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    if settings.db_key:
        import sqlcipher3

        from scaner.db import sqlcipher as cipher

        # First connect asserts the database really opened encrypted
        # (F-SEC-005); later connections skip the integrity check, which is a
        # full scan and too costly per connection.
        state = {"asserted": False}

        def creator():
            conn = sqlcipher3.connect(str(settings.db_path), check_same_thread=False)
            # The key cannot be bound as a parameter: SQLCipher rejects
            # "PRAGMA key = ?". apply_key contains it instead (F-SEC-006).
            cipher.apply_key(conn, settings.db_key)
            if not state["asserted"]:
                cipher.assert_encrypted(conn, settings.db_key,
                                        integrity_check=True)
                state["asserted"] = True
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA foreign_keys = ON")
            # Concurrent readers and one writer is WAL's normal case, but a
            # writer still takes a lock. Wait for it rather than failing the
            # operator's request with "database is locked".
            conn.execute("PRAGMA busy_timeout = 5000")
            return conn

        # echo stays off: a keyed statement must never reach the logs.
        #
        # The pool is named explicitly, and that is not a detail. A
        # ``sqlite://`` URL makes SQLAlchemy choose SingletonThreadPool,
        # whose default size is five: it keeps one connection per thread and
        # closes the excess once more threads than that have one. FastAPI
        # runs these synchronous endpoints on a thread pool far larger than
        # five, so a sixth concurrent request could close a connection a
        # fifth was still using -- "Cannot operate on a closed database", an
        # HTTP 500, or a reset mid-response.
        #
        # That is the encrypted path only. The plaintext path below gets a
        # file URL and therefore QueuePool, which is why the test suite,
        # which runs unencrypted, never saw it, while the Cases workspace --
        # four requests in one Promise.all -- showed an HTTP 500 banner to the
        # Product Owner, and F-PERF-001 recorded failures beginning at
        # concurrency six. Five, plus one.
        #
        # QueuePool reuses connections, which also matters here: SQLCipher
        # derives its key with 256,000 PBKDF2 iterations on every connect, so
        # a pool that discards connections is not merely unsafe, it is slow.
        return create_engine("sqlite://", creator=creator, echo=False,
                             poolclass=QueuePool, pool_size=10,
                             max_overflow=20, pool_pre_ping=True,
                             pool_recycle=3600)
    engine = create_engine(
        f"sqlite:///{settings.db_path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode = WAL")
        cur.execute("PRAGMA foreign_keys = ON")
        cur.execute("PRAGMA busy_timeout = 5000")
        cur.close()

    return engine


def get_engine():
    """The process-wide engine, created on first call."""
    global _engine
    if _engine is None:
        _engine = make_engine()
    return _engine


def get_session_factory():
    """The process-wide session factory, created on first call."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _session_factory


def reset_engine() -> None:
    """Drop the cached engine so the next use re-reads configuration.

    Intended for tests and for tooling that changes the environment after
    import; pairs with ``Settings.reload()``.
    """
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def __getattr__(name):
    """Expose ``engine`` and ``SessionLocal`` lazily (PEP 562)."""
    if name == "engine":
        return get_engine()
    if name == "SessionLocal":
        return get_session_factory()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def get_db():
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()
