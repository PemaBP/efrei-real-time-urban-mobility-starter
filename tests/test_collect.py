"""Tests de la collecte : retries, météo en mode dégradé, propagation des erreurs Dott."""
import pytest

from data_pipeline import collect
from starter.api.dott_api import GBFSError
from starter.api.weather_api import WeatherAPIError


@pytest.fixture(autouse=True)
def sans_attente(monkeypatch):
    """Les retries ne doivent pas ralentir les tests."""
    monkeypatch.setattr(collect.time, "sleep", lambda *_: None)


def test_with_retry_reussit_au_premier_essai():
    assert collect._with_retry(lambda: 42) == 42


def test_with_retry_reussit_apres_echecs():
    appels = {"n": 0}

    def instable():
        appels["n"] += 1
        if appels["n"] < 3:
            raise GBFSError("panne temporaire")
        return "ok"

    assert collect._with_retry(instable, retries=3) == "ok"
    assert appels["n"] == 3


def test_with_retry_abandonne_apres_le_dernier_essai():
    appels = {"n": 0}

    def toujours_ko():
        appels["n"] += 1
        raise WeatherAPIError("panne")

    with pytest.raises(WeatherAPIError):
        collect._with_retry(toujours_ko, retries=3)
    assert appels["n"] == 3


def test_snapshot_complet(monkeypatch):
    monkeypatch.setattr(collect, "get_vehicles", lambda: [{"bike_id": "a"}])
    monkeypatch.setattr(collect, "get_current_weather", lambda lat, lon: {"current": {"lat": lat}})
    monkeypatch.setenv("WEATHER_LATITUDE", "48.9")
    snap = collect.collect_snapshot()
    assert snap["vehicles"] == [{"bike_id": "a"}]
    assert snap["weather"] == {"current": {"lat": 48.9}}
    assert snap["collected_at"].tzinfo is not None


def test_snapshot_meteo_indisponible_mode_degrade(monkeypatch):
    def meteo_ko(lat, lon):
        raise WeatherAPIError("Open-Meteo HS")

    monkeypatch.setattr(collect, "get_vehicles", lambda: [{"bike_id": "a"}])
    monkeypatch.setattr(collect, "get_current_weather", meteo_ko)
    snap = collect.collect_snapshot()
    assert snap["weather"] is None
    assert len(snap["vehicles"]) == 1


def test_snapshot_dott_indisponible_propage_l_erreur(monkeypatch):
    def dott_ko():
        raise GBFSError("Dott HS")

    monkeypatch.setattr(collect, "get_vehicles", dott_ko)
    with pytest.raises(GBFSError):
        collect.collect_snapshot()
