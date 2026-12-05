# Architecture

## Étape 1 : Setup
- Fork personnel du starter kit, travail sur la branche `dev`.
- Environnement de dev : WSL2 Ubuntu 24.04 + Docker Desktop + VS Code (extension WSL).
- Secrets exclus du dépôt via `.gitignore` ; variables documentées dans `.env.example`.

## Étape 2b : collecte et ETL
- Sources : Dott GBFS (`free_bike_status`, ~5000 véhicules, flux vivant) et Open-Meteo (météo actuelle Paris).
- Collecte : `data_pipeline/collect.py`, 3 tentatives avec délai croissant ; si la météo est indisponible, on continue en mode dégradé.
- ETL : `data_pipeline/transform.py`. Types forcés, valeurs manquantes et aberrantes rejetées (batterie hors 0..1, autonomie négative, coordonnées hors Paris), dédoublonnage sur `bike_id`.
- Normalisation : batterie en % (fraction × 100), autonomie en km (mètres / 1000), horodatage en UTC.
- Disponibilité (estimation, pas une garantie commerciale) : non désactivé ET non réservé.
- Niveaux de batterie : critique < 20 %, faible de 20 à 40 %, correct ≥ 40 %.

## Étape 2c : stockage
- Environnement local : Docker Compose (PostgreSQL 16, Cassandra 4.1 à un nœud, heap 512 Mo). Secrets dans `.env` (non versionné), modèle dans `.env.example`.
- PostgreSQL : `vehicles_current` (état courant, upsert + purge des véhicules absents du dernier instantané) et `ingestion_stats` (KPI agrégés + météo par ingestion, utilisés pour les courbes d'évolution).
- Cassandra : `vehicle_snapshots`, clé de partition `bike_id`, clustering `ingested_at DESC` (historique par véhicule). Keyspace `mobility`, RF=1 en local, RF=3 sur 3 nœuds en Kubernetes.
- Limite : `free_bike_status` ne liste que les véhicules libres, donc `is_disabled` et `is_reserved` valent toujours False dans les données observées.

## Étape 2d : API FastAPI
- Backend : `backend/` (`main.py` endpoints, `queries.py` SQL, `db.py` pool de connexions, `schemas.py` modèles Pydantic). Lecture seule sur PostgreSQL.
- Endpoints : `/health`, `/kpis`, `/vehicles`, `/vehicles/{bike_id}`, `/vehicle-types`, `/charts/battery-distribution`, `/charts/range-distribution`, `/charts/status`, `/charts/history`. Documentation interactive sur `/docs`.
- Filtres communs : batterie min/max, autonomie min/max, disponibilité, type de véhicule. Les bornes max sont exclues (`battery_max=20` → batterie < 20 %).
- Sécurité et robustesse : requêtes SQL paramétrées, validation des paramètres (422), 404 si véhicule inconnu, 503 si la base est injoignable (sans détail interne), mot de passe lu dans l'environnement uniquement.

## Étape 2e : dashboard Streamlit
- `frontend/app.py` : application Streamlit + Plotly + PyDeck, qui consomme uniquement l'API FastAPI (`API_URL`, aucune donnée codée en dur).
- 7 KPI, 5 graphiques (batterie, autonomie, statuts, évolution de la batterie moyenne, évolution des véhicules critiques), carte colorée (rouge < 20 %, orange 20-40 %, vert ≥ 40 %) avec fiche au clic.
- Filtres : batterie, autonomie, disponibilité, type de véhicule, période (graphiques d'évolution). Case « batterie critique » pour le cas d'usage < 20 %.
- Actualisation : manuelle (bouton) ou automatique toutes les 60 s ; date de dernière ingestion affichée. Cache de 20 s des appels API.
- Limite : les courbes d'évolution portent sur toute la flotte (agrégats `ingestion_stats`), elles ne tiennent pas compte des filtres.

## Rafraîchissement des données
- `python -m data_pipeline.run --loop --interval 300` : ingestion périodique (intervalle minimal de 60 s pour ménager les API publiques, configurable via `INGEST_INTERVAL_SECONDS`).
- Un cycle en échec est journalisé et la boucle continue ; arrêt propre sur SIGTERM/SIGINT (conteneur, Kubernetes).
- Le dashboard n'ingère pas : il lit l'API. Son bouton « Actualiser » vide seulement son cache de 20 s.


## Étape 3 : tests automatisés et couverture
Tests pytest (112) sur l'ETL, la collecte, le pipeline, l'API FastAPI, les requêtes SQL et le stockage.
PostgreSQL et Cassandra sont remplacés par des doubles de test : la suite tourne sans service externe
(dans Jenkins comme en local). Couverture mesurée avec pytest-cov (lignes + branches) : 99 %, seuil à 80 %
(`fail_under` dans `.coveragerc`). Périmètre exclu : `frontend/` (Streamlit, non testable sans navigateur),
`starter/main.py` (script de démonstration), `tests/` et `__init__.py`. Le rapport `coverage.xml`
est consommé par SonarQube à l'étape 5.