"""Requêtes SQL du backend. Toutes les valeurs passent en paramètres (%s)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from backend.db import get_cursor

CRITICAL_THRESHOLD = 20.0  # % : batterie critique (cahier des charges)


@dataclass
class VehicleFilters:
    """Filtres communs à tous les endpoints (None = pas de filtre)."""

    battery_min: float | None = None   # inclus
    battery_max: float | None = None   # EXCLU (battery_max=20 → batterie < 20 %)
    range_min_km: float | None = None  # inclus
    range_max_km: float | None = None  # EXCLU
    available: bool | None = None
    vehicle_type: str | None = None

    def where(self) -> tuple[str, list[Any]]:
        """Construit la clause WHERE et la liste des paramètres associés."""
        clauses: list[str] = []
        params: list[Any] = []
        if self.battery_min is not None:
            clauses.append("battery_percent >= %s")
            params.append(self.battery_min)
        if self.battery_max is not None:
            clauses.append("battery_percent < %s")
            params.append(self.battery_max)
        if self.range_min_km is not None:
            clauses.append("range_km >= %s")
            params.append(self.range_min_km)
        if self.range_max_km is not None:
            clauses.append("range_km < %s")
            params.append(self.range_max_km)
        if self.available is not None:
            clauses.append("is_available = %s")
            params.append(self.available)
        if self.vehicle_type is not None:
            clauses.append("vehicle_type_id = %s")
            params.append(self.vehicle_type)
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def _fetch_all(sql: str, params: list[Any] | tuple = ()) -> list[dict[str, Any]]:
    with get_cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def _fetch_one(sql: str, params: list[Any] | tuple = ()) -> dict[str, Any] | None:
    with get_cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def fetch_kpis(f: VehicleFilters) -> dict[str, Any]:
    where, params = f.where()
    row = _fetch_one(
        f"""
        SELECT COUNT(*) AS total_vehicles,
               COUNT(*) FILTER (WHERE is_available) AS available_vehicles,
               COUNT(*) FILTER (WHERE battery_percent < {CRITICAL_THRESHOLD}) AS critical_vehicles,
               COUNT(*) FILTER (WHERE is_disabled) AS disabled_vehicles,
               COUNT(*) FILTER (WHERE is_reserved) AS reserved_vehicles,
               ROUND(AVG(battery_percent)::numeric, 1)::float8 AS avg_battery_percent,
               ROUND(AVG(range_km)::numeric, 1)::float8 AS avg_range_km,
               MAX(ingested_at) AS last_ingested_at
        FROM vehicles_current{where}
        """,
        params,
    )
    return row or {}


def fetch_vehicles(f: VehicleFilters, limit: int) -> list[dict[str, Any]]:
    where, params = f.where()
    return _fetch_all(
        f"""
        SELECT bike_id, vehicle_type_id, lat, lon, battery_percent, range_km,
               is_disabled, is_reserved, is_available, battery_level,
               last_reported_at, ingested_at
        FROM vehicles_current{where}
        ORDER BY battery_percent ASC
        LIMIT %s
        """,
        params + [limit],
    )


def fetch_vehicle(bike_id: str) -> dict[str, Any] | None:
    return _fetch_one(
        """
        SELECT bike_id, vehicle_type_id, lat, lon, battery_percent, range_km,
               is_disabled, is_reserved, is_available, battery_level,
               last_reported_at, ingested_at
        FROM vehicles_current WHERE bike_id = %s
        """,
        (bike_id,),
    )


def fetch_vehicle_types() -> list[str]:
    rows = _fetch_all("SELECT DISTINCT vehicle_type_id FROM vehicles_current ORDER BY 1")
    return [r["vehicle_type_id"] for r in rows]


def _distribution(column: str, f: VehicleFilters) -> list[dict[str, Any]]:
    """Histogramme par tranches de 10 (0-10, ..., 90-100). `column` est une constante interne."""
    where, params = f.where()
    rows = _fetch_all(
        f"""
        SELECT LEAST(FLOOR({column} / 10) * 10, 90)::int AS bucket, COUNT(*) AS count
        FROM vehicles_current{where}
        GROUP BY bucket ORDER BY bucket
        """,
        params,
    )
    counts = {r["bucket"]: r["count"] for r in rows}
    # On renvoie toutes les tranches, y compris vides, pour un graphique régulier
    return [
        {"bucket_start": b, "bucket_end": b + 10, "label": f"{b}-{b + 10}", "count": counts.get(b, 0)}
        for b in range(0, 100, 10)
    ]


def fetch_battery_distribution(f: VehicleFilters) -> list[dict[str, Any]]:
    return _distribution("battery_percent", f)


def fetch_range_distribution(f: VehicleFilters) -> list[dict[str, Any]]:
    return _distribution("range_km", f)


def fetch_status(f: VehicleFilters) -> list[dict[str, Any]]:
    """Répartition des statuts (désactivé > réservé > disponible, sans double compte)."""
    where, params = f.where()
    row = _fetch_one(
        f"""
        SELECT COUNT(*) FILTER (WHERE is_disabled) AS disabled,
               COUNT(*) FILTER (WHERE is_reserved AND NOT is_disabled) AS reserved,
               COUNT(*) FILTER (WHERE is_available) AS available
        FROM vehicles_current{where}
        """,
        params,
    ) or {}
    return [
        {"status": "available", "count": row.get("available", 0)},
        {"status": "reserved", "count": row.get("reserved", 0)},
        {"status": "disabled", "count": row.get("disabled", 0)},
    ]


def fetch_history(limit: int, since: datetime | None) -> list[dict[str, Any]]:
    """Évolution des agrégats par ingestion, du plus ancien au plus récent."""
    where = "WHERE ingested_at >= %s" if since else ""
    params: list[Any] = [since] if since else []
    return _fetch_all(
        f"""
        SELECT * FROM (
            SELECT ingested_at, total_vehicles, available_vehicles, critical_vehicles,
                   avg_battery_percent, avg_range_km, temperature_c, precipitation_mm
            FROM ingestion_stats {where}
            ORDER BY ingested_at DESC LIMIT %s
        ) recent ORDER BY ingested_at ASC
        """,
        params + [limit],
    )


def fetch_last_ingestion() -> datetime | None:
    row = _fetch_one("SELECT MAX(ingested_at) AS last_ingested_at FROM ingestion_stats")
    return row["last_ingested_at"] if row else None