"""Tests du pipeline complet : codes de sortie 0/1/2/3, boucle, arrêt propre, CLI."""
import pandas as pd
import pytest

from data_pipeline import run
from starter.api.dott_api import GBFSError

VEHICULE = {
    "bike_id": "b1", "vehicle_type_id": "dott_bicycle", "lat": 48.85, "lon": 2.35,
    "current_fuel_percent": 0.5, "current_range_meters": 30000,
    "is_disabled": False, "is_reserved": False, "last_reported": 1796126400,
}


@pytest.fixture
def pipeline(monkeypatch):
    """Remplace collecte et stockages par des doubles ; renvoie la liste des appels."""
    from datetime import datetime, timezone

    appels = []
    snapshot = {
        "collected_at": datetime(2026, 12, 4, 10, tzinfo=timezone.utc),
        "vehicles": [VEHICULE],
        "weather": None,
    }
    monkeypatch.setattr(run, "collect_snapshot", lambda: snapshot)
    monkeypatch.setattr(run, "save_to_postgres", lambda df, agg: appels.append("pg"))
    monkeypatch.setattr(run, "save_to_cassandra", lambda df: appels.append("cass"))
    return appels, snapshot


def test_cycle_ok(pipeline):
    appels, _ = pipeline
    assert run.run_once() == 0
    assert appels == ["pg", "cass"]


def test_collecte_ko_code_1(monkeypatch):
    def ko():
        raise GBFSError("Dott HS")

    monkeypatch.setattr(run, "collect_snapshot", ko)
    assert run.run_once() == 1


def test_aucun_vehicule_valide_code_1(pipeline):
    appels, snapshot = pipeline
    snapshot["vehicles"] = [{**VEHICULE, "lat": 0.0}]
    assert run.run_once() == 1
    assert appels == []


def test_postgres_ko_code_2_cassandra_tentee_quand_meme(pipeline, monkeypatch):
    appels, _ = pipeline

    def pg_ko(df, agg):
        raise RuntimeError("PG down")

    monkeypatch.setattr(run, "save_to_postgres", pg_ko)
    assert run.run_once() == 2
    assert appels == ["cass"]


def test_cassandra_ko_code_3(pipeline, monkeypatch):
    def cass_ko(df):
        raise RuntimeError("Cassandra down")

    monkeypatch.setattr(run, "save_to_cassandra", cass_ko)
    assert run.run_once() == 3


def test_les_deux_bases_ko_garde_le_code_2(pipeline, monkeypatch):
    def ko(*_):
        raise RuntimeError("down")

    monkeypatch.setattr(run, "save_to_postgres", ko)
    monkeypatch.setattr(run, "save_to_cassandra", ko)
    assert run.run_once() == 2


class EvenementSansAttente:
    """Remplace threading.Event : wait() ne bloque pas (les tests restent rapides)."""

    def __init__(self):
        self._set = False

    def set(self):
        self._set = True

    def is_set(self):
        return self._set

    def wait(self, _timeout=None):
        return self._set


def _capture_signaux(monkeypatch):
    """Intercepte signal.signal pour pouvoir simuler un SIGTERM sans tuer pytest."""
    handlers = []
    monkeypatch.setattr(run.threading, "Event", EvenementSansAttente)
    monkeypatch.setattr(run.signal, "signal", lambda sig, h: handlers.append(h))
    return handlers


def test_boucle_s_arrete_proprement_sur_signal(monkeypatch):
    handlers = _capture_signaux(monkeypatch)
    cycles = []

    def cycle():
        cycles.append(1)
        handlers[0]()  # simule SIGTERM pendant le cycle
        return 0

    monkeypatch.setattr(run, "run_once", cycle)
    assert run.run_loop(60) == 0
    assert len(cycles) == 1


def test_boucle_continue_apres_un_cycle_en_echec(monkeypatch):
    handlers = _capture_signaux(monkeypatch)
    etat = {"n": 0}

    def cycle():
        etat["n"] += 1
        if etat["n"] == 1:
            raise RuntimeError("cycle cassé")
        handlers[0]()
        return 0

    monkeypatch.setattr(run, "run_once", cycle)
    assert run.run_loop(60) == 0
    assert etat["n"] == 2


def test_main_mode_unique(monkeypatch):
    monkeypatch.setattr(run, "run_once", lambda: 0)
    monkeypatch.setattr("sys.argv", ["run"])
    assert run.main() == 0


def test_main_mode_boucle_impose_un_minimum_de_60s(monkeypatch):
    recu = {}
    monkeypatch.setattr(run, "run_loop", lambda interval: recu.setdefault("i", interval) and 0)
    monkeypatch.setattr("sys.argv", ["run", "--loop", "--interval", "5"])
    run.main()
    assert recu["i"] == 60
