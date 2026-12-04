"""Tests des endpoints FastAPI (TestClient, backend.queries remplacé : aucune base nécessaire)."""
from datetime import datetime, timezone

import psycopg2
import pytest
from fastapi.testclient import TestClient

from backend import queries
from backend.main import app

client = TestClient(app)
NOW = datetime(2026, 12, 4, 10, tzinfo=timezone.utc)

VEHICULE = {
    "bike_id": "b1", "vehicle_type_id": "dott_bicycle", "lat": 48.85, "lon": 2.35,
    "battery_percent": 12.5, "range_km": 9.0, "is_disabled": False, "is_reserved": False,
    "is_available": True, "battery_level": "critical",
    "last_reported_at": NOW, "ingested_at": NOW,
}


def test_health_ok(monkeypatch):
    monkeypatch.setattr(queries, "fetch_last_ingestion", lambda: NOW)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["database"] == "up"


def test_health_503_si_postgres_injoignable(monkeypatch):
    def ko():
        raise psycopg2.OperationalError("down")

    monkeypatch.setattr(queries, "fetch_last_ingestion", ko)
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json()["database"] == "down"


def test_kpis_transmet_les_filtres(monkeypatch):
    recu = {}

    def faux_kpis(f):
        recu["f"] = f
        return {"total_vehicles": 10, "critical_vehicles": 2, "avg_battery_percent": 55.5}

    monkeypatch.setattr(queries, "fetch_kpis", faux_kpis)
    r = client.get("/kpis", params={"battery_max": 20, "available": "true", "vehicle_type": "dott_bicycle"})
    assert r.status_code == 200
    assert r.json()["total_vehicles"] == 10
    assert recu["f"].battery_max == 20
    assert recu["f"].available is True
    assert recu["f"].vehicle_type == "dott_bicycle"


def test_vehicles_liste(monkeypatch):
    monkeypatch.setattr(queries, "fetch_vehicles", lambda f, limit: [VEHICULE])
    r = client.get("/vehicles", params={"limit": 5})
    assert r.status_code == 200
    assert r.json()[0]["bike_id"] == "b1"
    assert r.json()[0]["battery_level"] == "critical"


def test_vehicle_detail_trouve(monkeypatch):
    monkeypatch.setattr(queries, "fetch_vehicle", lambda bike_id: VEHICULE)
    assert client.get("/vehicles/b1").json()["bike_id"] == "b1"


def test_vehicle_detail_404(monkeypatch):
    monkeypatch.setattr(queries, "fetch_vehicle", lambda bike_id: None)
    r = client.get("/vehicles/inconnu")
    assert r.status_code == 404
    assert r.json()["detail"] == "Véhicule introuvable"


def test_vehicle_types(monkeypatch):
    monkeypatch.setattr(queries, "fetch_vehicle_types", lambda: ["dott_bicycle"])
    assert client.get("/vehicle-types").json() == ["dott_bicycle"]


@pytest.mark.parametrize(
    "chemin, fonction, donnees",
    [
        ("/charts/battery-distribution", "fetch_battery_distribution",
         [{"label": "0-10", "bucket_start": 0, "bucket_end": 10, "count": 3}]),
        ("/charts/range-distribution", "fetch_range_distribution",
         [{"label": "0-10", "bucket_start": 0, "bucket_end": 10, "count": 1}]),
        ("/charts/status", "fetch_status", [{"status": "available", "count": 7}]),
    ],
)
def test_graphiques(monkeypatch, chemin, fonction, donnees):
    monkeypatch.setattr(queries, fonction, lambda f: donnees)
    r = client.get(chemin)
    assert r.status_code == 200
    assert r.json() == donnees


def test_historique(monkeypatch):
    point = {
        "ingested_at": NOW.isoformat(), "total_vehicles": 5, "available_vehicles": 4,
        "critical_vehicles": 1, "avg_battery_percent": 50.0, "avg_range_km": 20.0,
        "temperature_c": 8.0, "precipitation_mm": 0.0,
    }
    recu = {}

    def faux(limit, since):
        recu.update(limit=limit, since=since)
        return [point]

    monkeypatch.setattr(queries, "fetch_history", faux)
    r = client.get("/charts/history", params={"limit": 10, "since": "2026-12-01T00:00:00Z"})
    assert r.status_code == 200
    assert r.json()[0]["total_vehicles"] == 5
    assert recu["limit"] == 10 and recu["since"] is not None


@pytest.mark.parametrize(
    "params",
    [
        {"battery_min": 50, "battery_max": 20},   # min >= max
        {"range_min_km": 10, "range_max_km": 10},
        {"battery_min": -1},                      # hors bornes
        {"battery_max": 102},
        {"available": "peut-etre"},               # booléen invalide
    ],
)
def test_filtres_invalides_422(params):
    assert client.get("/kpis", params=params).status_code == 422


def test_limit_invalide_422():
    assert client.get("/vehicles", params={"limit": 0}).status_code == 422


def test_erreur_postgres_devient_503_sans_fuite(monkeypatch):
    def ko(f):
        raise psycopg2.OperationalError("password authentication failed for user mobility")

    monkeypatch.setattr(queries, "fetch_kpis", ko)
    r = client.get("/kpis")
    assert r.status_code == 503
    assert r.json() == {"detail": "Base de données indisponible"}
    assert "password" not in r.text


def test_documentation_openapi_disponible():
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert "/kpis" in r.json()["paths"]
