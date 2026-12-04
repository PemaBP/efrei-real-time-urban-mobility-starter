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