"""Camada de persistência (SQLAlchemy 2.x).

SQLite em desenvolvimento; PostgreSQL no servidor corporativo trocando apenas DATABASE_URL.
Em produção, substituir `create_all` por migrações Alembic (ver ARQUITETURA.md).
"""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal: sessionmaker | None = None


def init_engine(url: str | None = None):
    global _engine, _SessionLocal
    url = url or get_settings().database_url
    kwargs: dict = {"future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        db_path = url.replace("sqlite:///", "", 1)
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    _engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(_engine, "connect")
        def _fk_on(dbapi_conn, _):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_engine():
    if _engine is None:
        init_engine()
    return _engine


def create_schema() -> None:
    """Cria as tabelas da baseline (0.5.0). Tabelas introduzidas a partir da 0.6.0 NÃO são criadas aqui:
    entram somente por migração explícita e versionada (app/migracoes, tools/migrar_banco.py)."""
    from . import models  # noqa: F401  (registra os modelos)
    from .migracoes import tabelas_baseline
    Base.metadata.create_all(get_engine(), tables=tabelas_baseline(Base.metadata))


def SessionLocal() -> Session:
    if _SessionLocal is None:
        init_engine()
    return _SessionLocal()


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
