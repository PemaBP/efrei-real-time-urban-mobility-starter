"""Exécution manuelle du pipeline : collecte + ETL (le stockage arrive en 2c)."""
from __future__ import annotations

import logging
import os

from starter.api.dott_api import GBFSError

from data_pipeline.collect import collect_snapshot
from data_pipeline.transform import transform_vehicles, transform_weather

logger = logging.getLogger(__name__)


def main() -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s : %(message)s",
    )
    try:
        snapshot = collect_snapshot()
    except GBFSError as exc:
        logger.error("Collecte Dott impossible : %s", exc)
        return 1

    df, stats = transform_vehicles(snapshot["vehicles"], snapshot["collected_at"])
    weather = transform_weather(snapshot["weather"])

    print("\n=== RÉSUMÉ ETL ===")
    print(stats)
    print(df.head(3).to_string())
    print("\nNiveaux de batterie :\n", df["battery_level"].value_counts().to_string())
    print("\nDisponibles :\n", df["is_available"].value_counts().to_string())
    print(f"\nBatterie moyenne : {df['battery_percent'].mean():.1f} %")
    print(f"Autonomie moyenne : {df['range_km'].mean():.1f} km")
    print("\nMétéo :", weather)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())