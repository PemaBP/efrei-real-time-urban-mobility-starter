"""Tests du stockage PostgreSQL et Cassandra (drivers remplacés par des doubles, aucun service requis)."""
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from data_pipeline import storage
from data_pipeline.transform import compute_stats, transform_vehicles

INGESTED = datetime(2026, 12, 4, 10, tzinfo=timezone.utc)
RAW = {
    "bike_id": "b1", "vehicle_type_id": "dott_bicycle", "lat": 48.85, "lon": 2.35,
    "current_fuel_percent": 0.5, "current_range_meters": 30000,
    "is_disabled": False, "is_reserved": False, "last_reported": 1796126400,
}


@pytest.fixture
def df():
    return transform_vehicles([RAW], INGESTED)[0]


def test_connexion_postgres_lit_l_environnement(monkeypatch):
    connect = MagicMock()
    monkeypatch.setattr(storage.psycopg2, "connect", connect)
    storage.get_pg_connection()
    kw = connect.call_args.kwargs
    assert kw["host"] == "pg-test" and kw["password"] == "mot-de-passe-de-test"


def test_connexion_postgres_sans_mot_de_passe(monkeypatch):
    monkeypatch.delenv("POSTGRES_PASSWORD")
    with pytest.raises(KeyError):
        storage.get_pg_connection()


def test_vehicle_rows_types_python_natifs(df):
    ligne = storage._vehicle_rows(df)[0]
    assert ligne[0] == "b1"
    assert type(ligne[8]) is bool       # psycopg2 ne gère pas numpy.bool_
    assert type(ligne[2]) is float
    assert ligne[10].tzinfo is not None  # last_reported_at


def test_save_to_postgres_une_transaction(monkeypatch, df):
    conn = MagicMock()
    execute_values = MagicMock()
    monkeypatch.setattr(storage, "get_pg_connection", lambda: conn)
    monkeypatch.setattr(storage, "execute_values", execute_values)
    stats = compute_stats(df, INGESTED)

    storage.save_to_postgres(df, stats)

    cur = conn.cursor.return_value.__enter__.return_value
    sqls = [c.args[0] for c in cur.execute.call_args_list]
    assert any("CREATE TABLE IF NOT EXISTS vehicles_current" in s for s in sqls)
    assert any("DELETE FROM vehicles_current" in s for s in sqls)  # purge des véhicules disparus
    assert any("INSERT INTO ingestion_stats" in s for s in sqls)
    execute_values.assert_called_once()
    conn.close.assert_called_once()


def test_save_to_postgres_ferme_la_connexion_meme_en_erreur(monkeypatch, df):
    conn = MagicMock()
    monkeypatch.setattr(storage, "get_pg_connection", lambda: conn)

    def ko(*a, **k):
        raise RuntimeError("insert impossible")

    monkeypatch.setattr(storage, "execute_values", ko)
    with pytest.raises(RuntimeError):
        storage.save_to_postgres(df, compute_stats(df, INGESTED))
    conn.close.assert_called_once()


def test_cluster_cassandra_hotes_et_port(monkeypatch):
    cluster = MagicMock()
    monkeypatch.setattr(storage, "Cluster", cluster)
    monkeypatch.setenv("CASSANDRA_PORT", "9043")
    storage.get_cassandra_cluster()
    assert cluster.call_args.args[0] == ["cass-a", "cass-b"]
    assert cluster.call_args.kwargs["port"] == 9043


def test_init_cassandra_keyspace_avec_rf_configurable():
    session = MagicMock()
    keyspace = storage.init_cassandra(session)
    assert keyspace == "mobility_test"
    creation = session.execute.call_args_list[0].args[0]
    assert "CREATE KEYSPACE IF NOT EXISTS mobility_test" in creation
    assert "'replication_factor': 3" in creation  # RF lu dans CASSANDRA_RF
    session.set_keyspace.assert_called_once_with("mobility_test")
    assert "vehicle_snapshots" in session.execute.call_args_list[1].args[0]


def test_save_to_cassandra_ecrit_un_snapshot_par_vehicule(monkeypatch, df):
    cluster = MagicMock()
    executer = MagicMock()
    monkeypatch.setattr(storage, "get_cassandra_cluster", lambda: cluster)
    monkeypatch.setattr(storage, "execute_concurrent_with_args", executer)

    storage.save_to_cassandra(df)

    params = executer.call_args.args[2]
    assert len(params) == 1 and params[0][0] == "b1"
    assert type(params[0][6]) is bool
    cluster.shutdown.assert_called_once()


def test_save_to_cassandra_ferme_le_cluster_en_erreur(monkeypatch, df):
    cluster = MagicMock()

    def ko(*a, **k):
        raise RuntimeError("timeout")

    monkeypatch.setattr(storage, "get_cassandra_cluster", lambda: cluster)
    monkeypatch.setattr(storage, "execute_concurrent_with_args", ko)
    with pytest.raises(RuntimeError):
        storage.save_to_cassandra(df)
    cluster.shutdown.assert_called_once()
