"""Accès PostgreSQL : pool de connexions créé à la demande."""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

from dotenv import load_dotenv
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool

load_dotenv()

_pool: ThreadedConnectionPool | None = None


def get_pool() -> ThreadedConnectionPool:
    """Crée le pool au premier usage (permet d'importer le module sans base, ex. en test)."""
    global _pool
    if _pool is None:
        _pool = ThreadedConnectionPool(
            1,
            20,
            host=os.getenv("POSTGRES_HOST", "localhost"),
            port=int(os.getenv("POSTGRES_PORT", "5432")),
            dbname=os.getenv("POSTGRES_DB", "mobility"),
            user=os.getenv("POSTGRES_USER", "mobility"),
            password=os.environ["POSTGRES_PASSWORD"],  # jamais de valeur par défaut
        )
    return _pool


@contextmanager
def get_cursor() -> Iterator[RealDictCursor]:
    """Fournit un curseur (lignes sous forme de dict) et restitue la connexion au pool."""
    pool = get_pool()
    conn = pool.getconn()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)