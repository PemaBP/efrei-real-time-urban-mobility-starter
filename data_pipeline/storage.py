"""Stockage : PostgreSQL (état courant + agrégats) et Cassandra (snapshots historiques)."""
from __future__ import annotations

import logging
import os
from typing import Any

import pandas as pd
import psycopg2
from cassandra.cluster import Cluster
from cassandra.concurrent import execute_concurrent_with_args
from cassandra.io.asyncioreactor import AsyncioConnection
from cassandra.policies import DCAwareRoundRobinPolicy
from dotenv import load_dotenv
from psycopg2.extras import execute_values

load_dotenv()
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- PostgreSQL
PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS vehicles_current (
    bike_id          TEXT PRIMARY KEY,
    vehicle_type_id  TEXT NOT NULL,
    lat              DOUBLE PRECISION NOT NULL,
    lon              DOUBLE PRECISION NOT NULL,
    battery_percent  DOUBLE PRECISION NOT NULL,
    range_km         DOUBLE PRECISION NOT NULL,
    is_disabled      BOOLEAN NOT NULL,
    is_reserved      BOOLEAN NOT NULL,
    is_available     BOOLEAN NOT NULL,
    battery_level    TEXT NOT NULL,
    last_reported_at TIMESTAMPTZ NOT NULL,
    ingested_at      TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vehicles_battery ON vehicles_current (battery_percent);

CREATE TABLE IF NOT EXISTS ingestion_stats (
    ingested_at         TIMESTAMPTZ PRIMARY KEY,
    total_vehicles      INTEGER NOT NULL,
    available_vehicles  INTEGER NOT NULL,
    disabled_vehicles   INTEGER NOT NULL,
    reserved_vehicles   INTEGER NOT NULL,
    critical_vehicles   INTEGER NOT NULL,
    avg_battery_percent DOUBLE PRECISION,
    avg_range_km        DOUBLE PRECISION,
    temperature_c       DOUBLE PRECISION,
    humidity_pct        DOUBLE PRECISION,
    precipitation_mm    DOUBLE PRECISION,
    wind_kmh            DOUBLE PRECISION
);
"""

VEHICLE_COLUMNS = [
    "bike_id", "vehicle_type_id", "lat", "lon", "battery_percent", "range_km",
    "is_disabled", "is_reserved", "is_available", "battery_level",
    "last_reported_at", "ingested_at",
]
_UPDATE_SET = ", ".join(f"{c} = EXCLUDED.{c}" for c in VEHICLE_COLUMNS if c != "bike_id")
UPSERT_SQL = (
    f"INSERT INTO vehicles_current ({', '.join(VEHICLE_COLUMNS)}) VALUES %s "
    f"ON CONFLICT (bike_id) DO UPDATE SET {_UPDATE_SET}"
)

STATS_SQL = """
INSERT INTO ingestion_stats (
    ingested_at, total_vehicles, available_vehicles, disabled_vehicles,
    reserved_vehicles, critical_vehicles, avg_battery_percent, avg_range_km,
    temperature_c, humidity_pct, precipitation_mm, wind_kmh
) VALUES (
    %(ingested_at)s, %(total_vehicles)s, %(available_vehicles)s, %(disabled_vehicles)s,
    %(reserved_vehicles)s, %(critical_vehicles)s, %(avg_battery_percent)s, %(avg_range_km)s,
    %(temperature_c)s, %(humidity_pct)s, %(precipitation_mm)s, %(wind_kmh)s
) ON CONFLICT (ingested_at) DO NOTHING
"""


def get_pg_connection():
    """Ouvre une connexion PostgreSQL à partir des variables d'environnement."""
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "mobility"),
        user=os.getenv("POSTGRES_USER", "mobility"),
        password=os.environ["POSTGRES_PASSWORD"],  # jamais de valeur par défaut
    )


def _vehicle_rows(df: pd.DataFrame) -> list[tuple]:
    """Convertit le DataFrame en tuples Python natifs (psycopg2 ne gère pas numpy.bool_)."""
    return [
        (
            r.bike_id, r.vehicle_type_id, float(r.lat), float(r.lon),
            float(r.battery_percent), float(r.range_km),
            bool(r.is_disabled), bool(r.is_reserved), bool(r.is_available),
            r.battery_level,
            r.last_reported_at.to_pydatetime(), r.ingested_at.to_pydatetime(),
        )
        for r in df.itertuples(index=False)
    ]


def save_to_postgres(df: pd.DataFrame, stats: dict[str, Any]) -> None:
    """Met à jour l'état courant (upsert + purge des véhicules disparus) et les agrégats.

    Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
    """
    conn = get_pg_connection()
    try:
        with conn, conn.cursor() as cur:
            cur.execute(PG_SCHEMA)
            execute_values(cur, UPSERT_SQL, _vehicle_rows(df), page_size=1000)
            # "Courant" = dernier instantané : on retire les véhicules absents de celui-ci
            cur.execute("DELETE FROM vehicles_current WHERE ingested_at < %s", (stats["ingested_at"],))
            cur.execute(STATS_SQL, stats)
        logger.info("PostgreSQL : %s véhicules courants écrits", len(df))
    finally:
        conn.close()


# ----------------------------------------------------------------- Cassandra
def get_cassandra_cluster() -> Cluster:
    """Crée le cluster Cassandra (reactor asyncio : compatible Python 3.12)."""
    hosts = os.getenv("CASSANDRA_HOSTS", "localhost").split(",")
    port = int(os.getenv("CASSANDRA_PORT", "9042"))
    return Cluster(hosts, port=port, connection_class=AsyncioConnection)


def init_cassandra(session) -> str:
    """Crée le keyspace (RF configurable) et la table des snapshots. Retourne le keyspace."""
    keyspace = os.getenv("CASSANDRA_KEYSPACE", "mobility")
    rf = int(os.getenv("CASSANDRA_RF", "1"))
    session.execute(
        f"CREATE KEYSPACE IF NOT EXISTS {keyspace} "
        f"WITH replication = {{'class': 'SimpleStrategy', 'replication_factor': {rf}}}"
    )
    session.set_keyspace(keyspace)
    session.execute(
        """
        CREATE TABLE IF NOT EXISTS vehicle_snapshots (
            bike_id         text,
            ingested_at     timestamp,
            lat             double,
            lon             double,
            battery_percent double,
            range_km        double,
            is_available    boolean,
            battery_level   text,
            PRIMARY KEY ((bike_id), ingested_at)
        ) WITH CLUSTERING ORDER BY (ingested_at DESC)
        """
    )
    return keyspace


def save_to_cassandra(df: pd.DataFrame) -> None:
    """Ajoute un snapshot par véhicule (historique, jamais écrasé)."""
    cluster = get_cassandra_cluster()
    try:
        session = cluster.connect()
        init_cassandra(session)
        insert = session.prepare(
            "INSERT INTO vehicle_snapshots "
            "(bike_id, ingested_at, lat, lon, battery_percent, range_km, is_available, battery_level) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        )
        params = [
            (
                r.bike_id, r.ingested_at.to_pydatetime(), float(r.lat), float(r.lon),
                float(r.battery_percent), float(r.range_km), bool(r.is_available), r.battery_level,
            )
            for r in df.itertuples(index=False)
        ]
        execute_concurrent_with_args(session, insert, params, concurrency=50, raise_on_first_error=True)
        logger.info("Cassandra : %s snapshots écrits", len(params))
    finally:
        cluster.shutdown()