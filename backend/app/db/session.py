from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.db.migrations.runner import ensure_sqlite_pragmas, run_migrations


def create_db_engine(database_url: str, *, echo: bool = False) -> Engine:
    """Create configured SQLAlchemy engine with strict foreign-key and SQLite lock handling."""
    is_sqlite = database_url.startswith("sqlite")
    is_memory = ":memory:" in database_url or "mode=memory" in database_url
    connect_args: dict[str, object] = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(database_url, echo=echo, connect_args=connect_args, future=True)

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _on_connect(dbapi_conn: object, _: object) -> None:
            ensure_sqlite_pragmas(dbapi_conn, is_memory=is_memory)

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create non-expiring SQLAlchemy session factory."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def initialize_database(database_url: str) -> tuple[Engine, sessionmaker[Session]]:
    """Initialize SQLAlchemy engine, apply non-destructive migrations, and build factory."""
    engine = create_db_engine(database_url)
    run_migrations(engine)
    return engine, create_session_factory(engine)


def get_db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yield scoped SQLAlchemy session ensuring clean rollback/close."""
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
