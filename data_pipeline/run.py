"""Pipeline complet : collecte → ETL → stockage PostgreSQL + Cassandra."""
from __future__ import annotations

import logging
import os

import argparse
import signal
import threading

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


def run_loop(interval: int) -> int:
    """Exécute le pipeline en boucle ; une erreur de cycle n'arrête pas la boucle."""
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())  # arrêt propre (Docker / Kubernetes)
    signal.signal(signal.SIGINT, lambda *_: stop.set())   # Ctrl+C
    logger.info("Mode boucle : une ingestion toutes les %s s", interval)
    while not stop.is_set():
        try:
            code = run_once()
            logger.info("Cycle terminé (code %s), prochain dans %s s", code, interval)
        except Exception:  # noqa: BLE001
            logger.exception("Cycle en échec, la boucle continue")
        stop.wait(interval)
    logger.info("Arrêt demandé, fin de la boucle")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Pipeline Dott + Open-Meteo")
    parser.add_argument("--loop", action="store_true", help="exécution périodique")
    parser.add_argument(
        "--interval",
        type=int,
        default=int(os.getenv("INGEST_INTERVAL_SECONDS", "300")),
        help="secondes entre deux ingestions (minimum 60)",
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s : %(message)s",
    )
    if args.loop:
        return run_loop(max(args.interval, 60))  # on ménage les API publiques
    return run_once()


if __name__ == "__main__":
    raise SystemExit(main())