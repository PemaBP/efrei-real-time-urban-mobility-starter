"""Modèles de réponse de l'API (documentés dans /docs)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class Health(BaseModel):
    status: str
    database: str
    last_ingestion: datetime | None = None


class Kpis(BaseModel):
    total_vehicles: int = 0
    available_vehicles: int = 0
    critical_vehicles: int = 0
    disabled_vehicles: int = 0
    reserved_vehicles: int = 0
    avg_battery_percent: float | None = None
    avg_range_km: float | None = None
    last_ingested_at: datetime | None = None


class Vehicle(BaseModel):
    bike_id: str
    vehicle_type_id: str
    lat: float
    lon: float
    battery_percent: float
    range_km: float
    is_disabled: bool
    is_reserved: bool
    is_available: bool
    battery_level: str  # critical (< 20 %), low (20-40 %), ok (>= 40 %)
    last_reported_at: datetime
    ingested_at: datetime


class Bucket(BaseModel):
    label: str
    bucket_start: int
    bucket_end: int
    count: int


class StatusCount(BaseModel):
    status: str
    count: int


class HistoryPoint(BaseModel):
    ingested_at: datetime
    total_vehicles: int
    available_vehicles: int
    critical_vehicles: int
    avg_battery_percent: float | None = None
    avg_range_km: float | None = None
    temperature_c: float | None = None
    precipitation_mm: float | None = None