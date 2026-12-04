"""ETL : nettoyage, validation et normalisation des données collectées."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

# Boîte englobante approximative de Paris (coordonnées aberrantes rejetées)
LAT_MIN, LAT_MAX = 48.75, 48.97
LON_MIN, LON_MAX = 2.15, 2.55

# Seuils d'affichage de la batterie (en %)
CRITICAL_THRESHOLD = 20.0
LOW_THRESHOLD = 40.0

REQUIRED_COLUMNS = [
    "bike_id", "lat", "lon",
    "current_fuel_percent", "current_range_meters", "last_reported",
]
OUTPUT_COLUMNS = [
    "bike_id", "vehicle_type_id", "lat", "lon",
    "battery_percent", "range_km", "is_disabled", "is_reserved",
    "is_available", "battery_level", "last_reported_at", "ingested_at",
]


def transform_vehicles(
    raw_vehicles: list[dict[str, Any]],
    ingested_at: datetime | None = None,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Nettoie les véhicules bruts. Retourne (DataFrame propre, statistiques)."""
    ingested_at = ingested_at or datetime.now(timezone.utc)
    received = len(raw_vehicles)

    df = pd.DataFrame(raw_vehicles)
    # Colonnes absentes du flux : on les crée vides pour que le reste du code reste simple
    for col in REQUIRED_COLUMNS + ["vehicle_type_id", "is_disabled", "is_reserved"]:
        if col not in df.columns:
            df[col] = None

    # 1. Types : conversion numérique, les valeurs invalides deviennent NaN
    for col in ["lat", "lon", "current_fuel_percent", "current_range_meters", "last_reported"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # 2. Valeurs manquantes sur les champs essentiels
    df = df.dropna(subset=REQUIRED_COLUMNS)
    df = df[df["bike_id"].astype(str).str.len() > 0]

    # 3. Valeurs aberrantes : batterie (fraction 0..1), autonomie, coordonnées
    df = df[df["current_fuel_percent"].between(0, 1)]
    df = df[df["current_range_meters"] >= 0]
    df = df[df["lat"].between(LAT_MIN, LAT_MAX) & df["lon"].between(LON_MIN, LON_MAX)]

    # 4. Doublons : on garde la remontée la plus récente par véhicule
    df = df.sort_values("last_reported").drop_duplicates(subset="bike_id", keep="last")

    # 5. Booléens : valeur absente = False (règle documentée)
    for col in ["is_disabled", "is_reserved"]:
        df[col] = df[col].astype("boolean").fillna(False).astype(bool)
    df["vehicle_type_id"] = df["vehicle_type_id"].fillna("unknown")

    # 6. Normalisation des unités et colonnes dérivées
    df["battery_percent"] = (df["current_fuel_percent"] * 100).round(1)
    df["range_km"] = (df["current_range_meters"] / 1000).round(2)
    # Disponibilité estimée : ni désactivé ni réservé (pas une garantie commerciale)
    df["is_available"] = ~(df["is_disabled"] | df["is_reserved"])
    df["battery_level"] = pd.cut(
        df["battery_percent"],
        bins=[-float("inf"), CRITICAL_THRESHOLD, LOW_THRESHOLD, float("inf")],
        labels=["critical", "low", "ok"],
        right=False,
    ).astype(str)
    df["last_reported_at"] = pd.to_datetime(df["last_reported"], unit="s", utc=True)
    df["ingested_at"] = ingested_at

    df = df[OUTPUT_COLUMNS].reset_index(drop=True)
    stats = {"received": received, "kept": len(df), "rejected": received - len(df)}
    logger.info("ETL véhicules : %s", stats)
    return df, stats


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def transform_weather(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """Aplatit la réponse Open-Meteo en un enregistrement simple (ou None)."""
    if not payload or not isinstance(payload.get("current"), dict):
        return None
    current = payload["current"]
    try:
        # Open-Meteo renvoie l'heure locale (Europe/Paris) : on convertit en UTC
        observed_at = (
            pd.Timestamp(current["time"]).tz_localize("Europe/Paris").tz_convert("UTC").to_pydatetime()
        )
    except (KeyError, ValueError, TypeError):
        observed_at = None
    return {
        "observed_at": observed_at,
        "latitude": _to_float(payload.get("latitude")),
        "longitude": _to_float(payload.get("longitude")),
        "temperature_c": _to_float(current.get("temperature_2m")),
        "humidity_pct": _to_float(current.get("relative_humidity_2m")),
        "precipitation_mm": _to_float(current.get("precipitation")),
        "wind_kmh": _to_float(current.get("wind_speed_10m")),
    }

def compute_stats(
    df: pd.DataFrame,
    ingested_at: datetime,
    weather: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Calcule les KPI agrégés d'une ingestion (stockés dans ingestion_stats)."""
    weather = weather or {}
    has_rows = len(df) > 0
    return {
        "ingested_at": ingested_at,
        "total_vehicles": int(len(df)),
        "available_vehicles": int(df["is_available"].sum()),
        "disabled_vehicles": int(df["is_disabled"].sum()),
        "reserved_vehicles": int(df["is_reserved"].sum()),
        "critical_vehicles": int((df["battery_level"] == "critical").sum()),
        "avg_battery_percent": float(df["battery_percent"].mean()) if has_rows else None,
        "avg_range_km": float(df["range_km"].mean()) if has_rows else None,
        "temperature_c": weather.get("temperature_c"),
        "humidity_pct": weather.get("humidity_pct"),
        "precipitation_mm": weather.get("precipitation_mm"),
        "wind_kmh": weather.get("wind_kmh"),
    }