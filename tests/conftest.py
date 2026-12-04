"""Configuration commune des tests : aucune base ni réseau réels, aucun secret."""
import pytest


@pytest.fixture(autouse=True)
def env_factice(monkeypatch):
    """Variables d'environnement factices (jamais de vrai mot de passe dans les tests)."""
    monkeypatch.setenv("POSTGRES_PASSWORD", "mot-de-passe-de-test")
    monkeypatch.setenv("POSTGRES_HOST", "pg-test")
    monkeypatch.setenv("CASSANDRA_HOSTS", "cass-a,cass-b")
    monkeypatch.setenv("CASSANDRA_RF", "3")
    monkeypatch.setenv("CASSANDRA_KEYSPACE", "mobility_test")
