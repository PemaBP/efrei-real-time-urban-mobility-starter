"""Tests de backend/queries.py : construction du WHERE et mise en forme (curseur remplacé)."""
from datetime import datetime, timezone

from backend import queries
from backend.queries import VehicleFilters

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


def test_where_sans_filtre():
    assert VehicleFilters().where() == ("", [])


def test_where_tous_les_filtres_parametres():
    f = VehicleFilters(10, 20, 5, 30, True, "dott_bicycle")
    sql, params = f.where()
    assert sql.startswith(" WHERE ")
    assert "battery_percent >= %s" in sql and "battery_percent < %s" in sql
    assert "range_km >= %s" in sql and "range_km < %s" in sql
    assert "is_available = %s" in sql and "vehicle_type_id = %s" in sql
    assert params == [10, 20, 5, 30, True, "dott_bicycle"]


def test_where_disponible_false_est_bien_applique():
    sql, params = VehicleFilters(available=False).where()
    assert "is_available" in sql and params == [False]


def test_where_aucune_valeur_inseree_dans_le_sql():
    """Protection contre l'injection SQL : seules des valeurs %s apparaissent."""
    sql, params = VehicleFilters(vehicle_type="x'; DROP TABLE vehicles_current;--").where()
    assert "DROP" not in sql
    assert "DROP" in params[0]


def test_fetch_all_et_fetch_one_utilisent_le_curseur(monkeypatch):
    class Curseur:
        def execute(self, sql, params):
            self.vu = (sql, params)

        def fetchall(self):
            return [{"a": 1}]

        def fetchone(self):
            return {"a": 2}

    cur = Curseur()

    class Ctx:
        def __enter__(self):
            return cur

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(queries, "get_cursor", lambda: Ctx())
    assert queries._fetch_all("SELECT 1") == [{"a": 1}]
    assert queries._fetch_one("SELECT 1", (3,)) == {"a": 2}
    assert cur.vu == ("SELECT 1", (3,))


def test_fetch_kpis_renvoie_la_ligne(monkeypatch):
    monkeypatch.setattr(queries, "_fetch_one", lambda sql, params=(): {"total_vehicles": 3})
    assert queries.fetch_kpis(VehicleFilters(battery_max=20)) == {"total_vehicles": 3}


def test_fetch_kpis_sans_ligne(monkeypatch):
    monkeypatch.setattr(queries, "_fetch_one", lambda sql, params=(): None)
    assert queries.fetch_kpis(VehicleFilters()) == {}


def test_fetch_vehicles_ajoute_la_limite(monkeypatch):
    vu = {}

    def faux(sql, params=()):
        vu["params"] = params
        return []

    monkeypatch.setattr(queries, "_fetch_all", faux)
    queries.fetch_vehicles(VehicleFilters(battery_max=20), 50)
    assert vu["params"] == [20, 50]


def test_fetch_vehicle(monkeypatch):
    monkeypatch.setattr(queries, "_fetch_one", lambda sql, params=(): {"bike_id": params[0]})
    assert queries.fetch_vehicle("b1") == {"bike_id": "b1"}


def test_fetch_vehicle_types(monkeypatch):
    monkeypatch.setattr(queries, "_fetch_all", lambda sql, params=(): [{"vehicle_type_id": "dott_bicycle"}])
    assert queries.fetch_vehicle_types() == ["dott_bicycle"]


def test_distribution_complete_les_tranches_vides(monkeypatch):
    monkeypatch.setattr(queries, "_fetch_all", lambda sql, params=(): [{"bucket": 10, "count": 4}, {"bucket": 90, "count": 2}])
    res = queries.fetch_battery_distribution(VehicleFilters())
    assert len(res) == 10
    assert res[1] == {"bucket_start": 10, "bucket_end": 20, "label": "10-20", "count": 4}
    assert res[0]["count"] == 0
    assert res[9]["count"] == 2


def test_range_distribution(monkeypatch):
    monkeypatch.setattr(queries, "_fetch_all", lambda sql, params=(): [])
    assert len(queries.fetch_range_distribution(VehicleFilters())) == 10


def test_fetch_status(monkeypatch):
    monkeypatch.setattr(queries, "_fetch_one", lambda sql, params=(): {"disabled": 1, "reserved": 2, "available": 3})
    res = {r["status"]: r["count"] for r in queries.fetch_status(VehicleFilters())}
    assert res == {"available": 3, "reserved": 2, "disabled": 1}


def test_fetch_status_sans_donnees(monkeypatch):
    monkeypatch.setattr(queries, "_fetch_one", lambda sql, params=(): None)
    assert all(r["count"] == 0 for r in queries.fetch_status(VehicleFilters()))


def test_fetch_history_avec_et_sans_date(monkeypatch):
    vu = []
    monkeypatch.setattr(queries, "_fetch_all", lambda sql, params=(): vu.append((sql, params)) or [])
    queries.fetch_history(10, None)
    queries.fetch_history(10, NOW)
    assert "WHERE ingested_at >= %s" not in vu[0][0] and vu[0][1] == [10]
    assert "WHERE ingested_at >= %s" in vu[1][0] and vu[1][1] == [NOW, 10]


def test_fetch_last_ingestion(monkeypatch):
    monkeypatch.setattr(queries, "_fetch_one", lambda sql, params=(): {"last_ingested_at": NOW})
    assert queries.fetch_last_ingestion() == NOW
    monkeypatch.setattr(queries, "_fetch_one", lambda sql, params=(): None)
    assert queries.fetch_last_ingestion() is None
