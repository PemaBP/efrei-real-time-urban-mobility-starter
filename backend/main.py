"""API REST FastAPI de Real-Time Urban Mobility Intelligence."""
from __future__ import annotations

import logging
from datetime import datetime

import psycopg2
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from backend import queries
from backend.queries import VehicleFilters
from backend.schemas import Bucket, Health, HistoryPoint, Kpis, StatusCount, Vehicle

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Real-Time Urban Mobility Intelligence API",
    version="1.0.0",
    description=(
        "Données des vélos Dott à Paris (Dott GBFS) enrichies par la météo (Open-Meteo). "
        "Tous les endpoints de données acceptent les mêmes filtres. "
        "La disponibilité est une estimation (ni désactivé, ni réservé), "
        "pas une garantie commerciale."
    ),
)


@app.exception_handler(psycopg2.Error)
async def database_error_handler(request: Request, exc: psycopg2.Error) -> JSONResponse:
    """Toute erreur PostgreSQL devient une 503 propre (sans fuite de détails internes)."""
    logger.error("Erreur base de données sur %s : %s", request.url.path, exc)
    return JSONResponse(status_code=503, content={"detail": "Base de données indisponible"})


def _check_range(low: float | None, high: float | None, name: str) -> None:
    if low is not None and high is not None and low >= high:
        raise HTTPException(status_code=422, detail=f"{name}_min doit être inférieur à {name}_max")


def get_filters(
    battery_min: float | None = Query(None, ge=0, le=100, description="Batterie minimale en % (incluse)"),
    battery_max: float | None = Query(
        None, ge=0, le=101, description="Batterie maximale en % (EXCLUE) : 20 → batterie < 20 %"
    ),
    range_min_km: float | None = Query(None, ge=0, description="Autonomie minimale en km (incluse)"),
    range_max_km: float | None = Query(None, ge=0, description="Autonomie maximale en km (exclue)"),
    available: bool | None = Query(None, description="true = disponibles, false = indisponibles"),
    vehicle_type: str | None = Query(None, max_length=50, description="Ex. dott_bicycle"),
) -> VehicleFilters:
    """Filtres communs, validés puis passés aux requêtes SQL."""
    _check_range(battery_min, battery_max, "battery")
    _check_range(range_min_km, range_max_km, "range")
    return VehicleFilters(battery_min, battery_max, range_min_km, range_max_km, available, vehicle_type)


@app.get("/health", response_model=Health, tags=["Supervision"])
def health():
    """État de l'API et de PostgreSQL (503 si la base est injoignable)."""
    try:
        return Health(status="ok", database="up", last_ingestion=queries.fetch_last_ingestion())
    except psycopg2.Error:
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "database": "down", "last_ingestion": None},
        )


@app.get("/kpis", response_model=Kpis, tags=["Indicateurs"])
def kpis(f: VehicleFilters = Depends(get_filters)):
    """Indicateurs : total, disponibles, critiques (< 20 %), désactivés, réservés, moyennes."""
    return queries.fetch_kpis(f)


@app.get("/vehicles", response_model=list[Vehicle], tags=["Carte"])
def vehicles(
    f: VehicleFilters = Depends(get_filters),
    limit: int = Query(6000, ge=1, le=20000, description="Nombre maximal de véhicules"),
):
    """Véhicules filtrés (position, batterie, statut), du plus faible niveau au plus élevé."""
    return queries.fetch_vehicles(f, limit)


@app.get("/vehicles/{bike_id}", response_model=Vehicle, tags=["Carte"])
def vehicle_detail(bike_id: str):
    """Fiche d'un véhicule (affichée au clic sur la carte)."""
    row = queries.fetch_vehicle(bike_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Véhicule introuvable")
    return row


@app.get("/vehicle-types", response_model=list[str], tags=["Filtres"])
def vehicle_types():
    """Types de véhicules présents (alimente le filtre du dashboard)."""
    return queries.fetch_vehicle_types()


@app.get("/charts/battery-distribution", response_model=list[Bucket], tags=["Graphiques"])
def battery_distribution(f: VehicleFilters = Depends(get_filters)):
    """Répartition des niveaux de batterie par tranches de 10 %."""
    return queries.fetch_battery_distribution(f)


@app.get("/charts/range-distribution", response_model=list[Bucket], tags=["Graphiques"])
def range_distribution(f: VehicleFilters = Depends(get_filters)):
    """Distribution des autonomies par tranches de 10 km."""
    return queries.fetch_range_distribution(f)


@app.get("/charts/status", response_model=list[StatusCount], tags=["Graphiques"])
def status_distribution(f: VehicleFilters = Depends(get_filters)):
    """Répartition des statuts : disponible, réservé, désactivé."""
    return queries.fetch_status(f)


@app.get("/charts/history", response_model=list[HistoryPoint], tags=["Graphiques"])
def history(
    limit: int = Query(200, ge=1, le=2000, description="Nombre maximal d'ingestions"),
    since: datetime | None = Query(None, description="Depuis cette date (ISO 8601)"),
):
    """Évolution de la batterie moyenne et des véhicules critiques (une ligne par ingestion)."""
    return queries.fetch_history(limit, since)