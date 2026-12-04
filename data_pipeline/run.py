"""Pipeline complet : collecte → ETL → stockage PostgreSQL + Cassandra."""
from __future__ import annotations

import logging
import os

from starter.api.dott_api import GBFSError

from data_pipeline.collect import collect_snapshot
from data_pipeline.storage import save_to_cassandra, save_to_postgres
from data_pipeline.transform import compute_stats, transform_vehicles, transform_weather

logger = logging.getLogger(__name__)


def run_once() -> int:
    """Exécute un cycle complet. 0 = OK, 1 = collecte/ETL KO, 2 = PostgreSQL KO, 3 = Cassandra KO."""
    try:
        snapshot = collect_snapshot()
    except GBFSError as exc:
        logger.error("Collecte Dott impossible : %s", exc)
        return 1

    ingested_at = snapshot["collected_at"]
    df, stats = transform_vehicles(snapshot["vehicles"], ingested_at)
    if df.empty:
        logger.error("Aucun véhicule valide, rien à stocker.")
        return 1
    weather = transform_weather(snapshot["weather"])
    aggregates = compute_stats(df, ingested_at, weather)

    code = 0
    # Chaque base est tentée séparément : la panne de l'une ne bloque pas l'autre
    try:
        save_to_postgres(df, aggregates)
    except Exception:  # noqa: BLE001
        logger.exception("Échec de l'écriture PostgreSQL")
        code = 2
    try:
        save_to_cassandra(df)
    except Exception:  # noqa: BLE001
        logger.exception("Échec de l'écriture Cassandra")
        code = code or 3

    print(f"ETL : {stats} | KPI : {aggregates}")
    return code


def main() -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s : %(message)s",
    )
    return run_once()


if __name__ == "__main__":
    raise SystemExit(main())