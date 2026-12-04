"""Tests de l'ETL : nettoyage, validation, normalisation (fonctions pures, sans réseau)."""
from datetime import datetime, timezone

import pytest

from data_pipeline import transform
from data_pipeline.transform import (
    _to_float,
    compute_stats,
    transform_vehicles,
    transform_weather,
)

INGESTED = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)


def veh(**kw):
    """Véhicule brut valide, modifiable champ par champ."""
    base = {
        "bike_id": "b1", "vehicle_type_id": "dott_bicycle",
        "lat": 48.8566, "lon": 2.3522,
        "current_fuel_percent": 0.5, "current_range_meters": 40000,
        "is_disabled": False, "is_reserved": False, "last_reported": 1796126400,
    }
    base.update(kw)
    return base


def test_vehicule_valide_normalise_les_unites():
    df, stats = transform_vehicles([veh(current_fuel_percent=0.724, current_range_meters=58123)], INGESTED)
    row = df.iloc[0]
    assert row["battery_percent"] == 72.4
    assert row["range_km"] == 58.12
    assert row["ingested_at"] == INGESTED
    assert row["last_reported_at"].tzinfo is not None
    assert stats == {"received": 1, "kept": 1, "rejected": 0}


def test_ingested_at_par_defaut():
    df, _ = transform_vehicles([veh()])
    assert df.iloc[0]["ingested_at"].tzinfo is not None


@pytest.mark.parametrize(
    "fuel, attendu",
    [(0.0, "critical"), (0.199, "critical"), (0.20, "low"), (0.399, "low"), (0.40, "ok"), (1.0, "ok")],
)
def test_niveaux_de_batterie_aux_bornes(fuel, attendu):
    df, _ = transform_vehicles([veh(current_fuel_percent=fuel)], INGESTED)
    assert df.iloc[0]["battery_level"] == attendu


@pytest.mark.parametrize(
    "mauvais",
    [
        {"lat": None},                              # valeur manquante
        {"current_fuel_percent": "abc"},            # type invalide
        {"current_fuel_percent": 1.5},              # batterie hors 0..1
        {"current_fuel_percent": -0.1},
        {"current_range_meters": -5},               # autonomie négative
        {"lat": 40.0, "lon": 2.35},                 # hors de Paris
        {"lon": 10.0},
        {"bike_id": ""},                            # identifiant vide
        {"last_reported": None},
    ],
)
def test_vehicules_invalides_rejetes(mauvais):
    df, stats = transform_vehicles([veh(**mauvais), veh(bike_id="ok")], INGESTED)
    assert list(df["bike_id"]) == ["ok"]
    assert stats["rejected"] == 1


def test_doublons_garde_la_remontee_la_plus_recente():
    anciens = veh(current_fuel_percent=0.9, last_reported=1000)
    recents = veh(current_fuel_percent=0.1, last_reported=2000)
    df, _ = transform_vehicles([recents, anciens], INGESTED)
    assert len(df) == 1
    assert df.iloc[0]["battery_percent"] == 10.0


def test_champs_optionnels_absents_valeurs_par_defaut():
    brut = veh()
    for cle in ("vehicle_type_id", "is_disabled", "is_reserved"):
        brut.pop(cle)
    df, _ = transform_vehicles([brut], INGESTED)
    row = df.iloc[0]
    assert row["vehicle_type_id"] == "unknown"
    assert not row["is_disabled"] and not row["is_reserved"]
    assert row["is_available"]


@pytest.mark.parametrize(
    "disabled, reserved, dispo",
    [(False, False, True), (True, False, False), (False, True, False), (True, True, False)],
)
def test_regle_de_disponibilite(disabled, reserved, dispo):
    df, _ = transform_vehicles([veh(is_disabled=disabled, is_reserved=reserved)], INGESTED)
    assert bool(df.iloc[0]["is_available"]) is dispo


def test_colonnes_de_sortie():
    df, _ = transform_vehicles([veh()], INGESTED)
    assert list(df.columns) == transform.OUTPUT_COLUMNS


def test_liste_vide_ne_plante_pas():
    df, stats = transform_vehicles([], INGESTED)
    assert df.empty
    assert stats == {"received": 0, "kept": 0, "rejected": 0}


def test_to_float():
    assert _to_float("3.5") == 3.5
    assert _to_float(None) is None
    assert _to_float("x") is None


def test_transform_weather_ok_convertit_en_utc():
    payload = {
        "latitude": 48.85, "longitude": 2.35,
        "current": {
            "time": "2026-12-04T11:00", "temperature_2m": 7.5,
            "relative_humidity_2m": 85, "precipitation": 0.2, "wind_speed_10m": 12.0,
        },
    }
    w = transform_weather(payload)
    assert w["temperature_c"] == 7.5
    assert w["humidity_pct"] == 85.0
    assert w["precipitation_mm"] == 0.2
    assert w["wind_kmh"] == 12.0
    assert w["observed_at"].hour == 10  # 11h Paris (hiver, UTC+1) -> 10h UTC


@pytest.mark.parametrize("payload", [None, {}, {"current": "invalide"}])
def test_transform_weather_absente_ou_invalide(payload):
    assert transform_weather(payload) is None


def test_transform_weather_heure_invalide():
    w = transform_weather({"current": {"time": "pas-une-date", "temperature_2m": 1}})
    assert w["observed_at"] is None
    assert w["temperature_c"] == 1.0


def test_compute_stats_avec_meteo():
    df, _ = transform_vehicles(
        [
            veh(bike_id="a", current_fuel_percent=0.1, current_range_meters=10000),
            veh(bike_id="b", current_fuel_percent=0.5, current_range_meters=30000),
            veh(bike_id="c", is_reserved=True, current_fuel_percent=0.9, current_range_meters=50000),
        ],
        INGESTED,
    )
    s = compute_stats(df, INGESTED, {"temperature_c": 8.0, "wind_kmh": 5.0})
    assert s["total_vehicles"] == 3
    assert s["available_vehicles"] == 2
    assert s["reserved_vehicles"] == 1
    assert s["disabled_vehicles"] == 0
    assert s["critical_vehicles"] == 1
    assert s["avg_battery_percent"] == pytest.approx(50.0)
    assert s["avg_range_km"] == pytest.approx(30.0)
    assert s["temperature_c"] == 8.0
    assert s["humidity_pct"] is None


def test_compute_stats_sans_vehicule_ni_meteo():
    df, _ = transform_vehicles([], INGESTED)
    s = compute_stats(df, INGESTED)
    assert s["total_vehicles"] == 0
    assert s["avg_battery_percent"] is None
    assert s["avg_range_km"] is None
    assert s["temperature_c"] is None
