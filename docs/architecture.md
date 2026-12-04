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