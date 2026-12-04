"""Collecte des données Dott GBFS et Open-Meteo avec reprise sur erreur."""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

from dotenv import load_dotenv

from starter.api.dott_api import GBFSError, get_vehicles
from starter.api.weather_api import WeatherAPIError, get_current_weather

load_dotenv()
logger = logging.getLogger(__name__)

T = TypeVar("T")


def _with_retry(func: Callable[[], T], retries: int = 3, delay: float = 2.0) -> T:
    """Exécute func ; en cas d'erreur réseau/API, réessaie avec un délai croissant."""
    for attempt in range(1, retries + 1):
        try:
            return func()
        except (GBFSError, WeatherAPIError) as exc:
            logger.warning("Tentative %s/%s échouée : %s", attempt, retries, exc)
            if attempt == retries:
                raise
            time.sleep(delay * attempt)
    raise RuntimeError("Inatteignable")  # pour satisfaire l'analyse statique


def collect_snapshot() -> dict[str, Any]:
    """Collecte un instantané : véhicules (obligatoire) et météo (facultative).

    Si Dott est indisponible, l'erreur est propagée (rien à stocker).
    Si Open-Meteo est indisponible, on continue en mode dégradé (météo = None).
    """
    collected_at = datetime.now(timezone.utc)
    vehicles = _with_retry(get_vehicles)

    latitude = float(os.getenv("WEATHER_LATITUDE", "48.8566"))
    longitude = float(os.getenv("WEATHER_LONGITUDE", "2.3522"))
    try:
        weather = _with_retry(lambda: get_current_weather(latitude, longitude))
    except WeatherAPIError as exc:
        logger.error("Météo indisponible, poursuite sans météo : %s", exc)
        weather = None

    return {"collected_at": collected_at, "vehicles": vehicles, "weather": weather}