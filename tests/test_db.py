"""Tests du pool PostgreSQL (psycopg2 remplacé par des doubles)."""
from unittest.mock import MagicMock

import pytest

from backend import db


@pytest.fixture(autouse=True)
def pool_vierge(monkeypatch):
    monkeypatch.setattr(db, "_pool", None)


def test_get_pool_cree_le_pool_une_seule_fois(monkeypatch):
    fabrique = MagicMock()
    monkeypatch.setattr(db, "ThreadedConnectionPool", fabrique)
    p1 = db.get_pool()
    p2 = db.get_pool()
    assert p1 is p2
    fabrique.assert_called_once()
    assert fabrique.call_args.kwargs["host"] == "pg-test"
    assert fabrique.call_args.kwargs["password"] == "mot-de-passe-de-test"


def test_get_pool_exige_un_mot_de_passe(monkeypatch):
    monkeypatch.delenv("POSTGRES_PASSWORD")
    with pytest.raises(KeyError):
        db.get_pool()


def test_get_cursor_commit_et_restitue_la_connexion(monkeypatch):
    pool = MagicMock()
    monkeypatch.setattr(db, "_pool", pool)
    with db.get_cursor():
        pass
    conn = pool.getconn.return_value
    conn.commit.assert_called_once()
    pool.putconn.assert_called_once_with(conn)


def test_get_cursor_rollback_en_cas_d_erreur(monkeypatch):
    pool = MagicMock()
    monkeypatch.setattr(db, "_pool", pool)
    with pytest.raises(ValueError):
        with db.get_cursor():
            raise ValueError("boom")
    conn = pool.getconn.return_value
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
    pool.putconn.assert_called_once_with(conn)
