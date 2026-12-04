"""Tests des chemins d'erreur des clients Dott et Open-Meteo (réseau simulé)."""
import pytest
import requests

from starter.api import dott_api, weather_api


class Reponse:
    def __init__(self, payload=None, json_invalide=False):
        self.payload, self.json_invalide = payload, json_invalide

    def raise_for_status(self):
        pass

    def json(self):
        if self.json_invalide:
            raise ValueError("pas du JSON")
        return self.payload


def _reseau_ko(*a, **k):
    raise requests.ConnectionError("réseau coupé")


def test_dott_erreur_reseau(monkeypatch):
    monkeypatch.setattr(dott_api.requests, "get", _reseau_ko)
    with pytest.raises(dott_api.GBFSError):
        dott_api._get_json("https://exemple.test")


def test_dott_json_invalide(monkeypatch):
    monkeypatch.setattr(dott_api.requests, "get", lambda *a, **k: Reponse(json_invalide=True))
    with pytest.raises(dott_api.GBFSError, match="JSON valide"):
        dott_api._get_json("https://exemple.test")


def test_dott_json_pas_un_objet(monkeypatch):
    monkeypatch.setattr(dott_api.requests, "get", lambda *a, **k: Reponse([1, 2]))
    with pytest.raises(dott_api.GBFSError, match="inattendu"):
        dott_api._get_json("https://exemple.test")


def test_dott_feed_introuvable(monkeypatch):
    monkeypatch.setattr(dott_api, "discover_feeds", lambda: {"autre": "https://x"})
    with pytest.raises(dott_api.GBFSError, match="introuvable"):
        dott_api.get_feed("free_bike_status")


def test_dott_get_vehicles_champ_invalide(monkeypatch):
    monkeypatch.setattr(dott_api, "get_feed", lambda name: {"data": {"bikes": "oups"}})
    with pytest.raises(dott_api.GBFSError):
        dott_api.get_vehicles()


@pytest.mark.parametrize("fonction", ["get_station_information", "get_station_status"])
def test_dott_stations(monkeypatch, fonction):
    monkeypatch.setattr(dott_api, "get_feed", lambda name: {"data": {"stations": [{"id": 1}]}})
    assert getattr(dott_api, fonction)() == [{"id": 1}]
    monkeypatch.setattr(dott_api, "get_feed", lambda name: {"data": {"stations": None}})
    with pytest.raises(dott_api.GBFSError):
        getattr(dott_api, fonction)()


def test_dott_discover_feeds_format_plat(monkeypatch):
    payload = {"data": {"feeds": [{"name": "a", "url": "u"}, {"name": "", "url": "v"}, "bruit"]}}
    monkeypatch.setattr(dott_api, "_get_json", lambda url: payload)
    assert dott_api.discover_feeds() == {"a": "u"}


def test_meteo_erreur_reseau(monkeypatch):
    monkeypatch.setattr(weather_api.requests, "get", _reseau_ko)
    with pytest.raises(weather_api.WeatherAPIError):
        weather_api.get_current_weather()


def test_meteo_json_invalide(monkeypatch):
    monkeypatch.setattr(weather_api.requests, "get", lambda *a, **k: Reponse(json_invalide=True))
    with pytest.raises(weather_api.WeatherAPIError, match="JSON valide"):
        weather_api.get_current_weather()
