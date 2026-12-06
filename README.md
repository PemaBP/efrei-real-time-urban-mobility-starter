# Real-Time Urban Mobility Intelligence

Projet individuel, EFREI Master 2 DE2, cours Intégration continue et déploiement continu (CI/CD).

Plateforme de suivi des vélos Dott en libre-service à Paris :

- **collecte** périodique des véhicules (Dott GBFS) et de la météo (Open-Meteo) ;
- **ETL** Python / Pandas (nettoyage, validation, normalisation) ;
- **stockage** : PostgreSQL pour l'état courant, Cassandra pour l'historique des snapshots ;
- **API** FastAPI et **dashboard** Streamlit ;
- **chaîne CI/CD** : GitHub, Jenkins, SonarQube, Docker Hub, déploiement sur Kubernetes (K3s) ;
- **Cassandra** en StatefulSet de 3 nœuds avec RF = 3, tests ONE / QUORUM / ALL et pannes ;
- **supervision** Prometheus et Grafana.

Le document de livraison complet (preuves, scénarios, captures) est dans `docs/Livrable_Urban_Mobility_Intelligence.docx`.

## Sommaire

1. [Architecture](#1-architecture)
2. [Contenu du dépôt](#2-contenu-du-dépôt)
3. [Prérequis](#3-prérequis)
4. [Démarrage rapide en local](#4-démarrage-rapide-en-local-docker-compose)
5. [Lancement sans conteneur](#5-lancement-sans-conteneur-développement)
6. [Variables d'environnement](#6-variables-denvironnement)
7. [Utiliser l'application](#7-utiliser-lapplication)
8. [Tests et couverture](#8-tests-et-couverture)
9. [Déploiement sur Kubernetes (K3s)](#9-déploiement-sur-kubernetes-k3s)
10. [Cassandra : RF = 3 et niveaux de cohérence](#10-cassandra--rf--3-et-niveaux-de-cohérence)
11. [Supervision : Prometheus et Grafana](#11-supervision--prometheus-et-grafana)
12. [Mise à jour et rollback](#12-mise-à-jour-et-rollback)
13. [CI/CD : Jenkins, SonarQube, Docker Hub](#13-cicd--jenkins-sonarqube-docker-hub)
14. [Dépannage](#14-dépannage)
15. [Sécurité](#15-sécurité)
16. [Documentation du dépôt](#16-documentation-du-dépôt)

---

## 1. Architecture

```
Dott GBFS ─┐                         ┌─> PostgreSQL (état courant, agrégats) ─┐
           ├─> Collecte + ETL ───────┤                                        ├─> API FastAPI ─> Dashboard Streamlit
Open-Meteo ┘   (Python / Pandas)     └─> Cassandra x3, RF = 3 (historique) ───┘

Git push (dev) ─> Jenkins ─> tests + SonarQube (Quality Gate ≥ 80 %) ─> build Docker ─> Docker Hub
                                                                     └─> déploiement SSH sur K3s (VM)

Supervision : Prometheus + Grafana (namespace monitoring), indépendants de l'application
```

**Rôle de chaque stockage**

| | PostgreSQL | Cassandra |
|---|---|---|
| Contenu | Dernier instantané des véhicules (`vehicles_current`) et agrégats par ingestion (`ingestion_stats`) | Un snapshot par véhicule et par ingestion (`vehicle_snapshots`), jamais écrasé |
| Alimentation | Une transaction : upsert, purge des véhicules disparus, insertion des agrégats | Écritures préparées et concurrentes |
| Utilisé par | L'API (KPI, carte, filtres, graphiques) | Historique et démonstration de la réplication RF = 3 |

**Règle de disponibilité.** Un véhicule est *disponible* s'il n'est ni désactivé ni réservé. C'est une estimation, pas une garantie commerciale. Le flux Dott `free_bike_status` ne liste que des véhicules libres : les compteurs « désactivés » et « réservés » valent donc 0 dans les données observées.

## 2. Contenu du dépôt

| Dossier ou fichier | Contenu |
|---|---|
| `starter/api/` | Clients Dott GBFS (`dott_api.py`) et Open-Meteo (`weather_api.py`) du starter kit |
| `data_pipeline/` | `collect.py` (collecte avec reprise sur erreur), `transform.py` (ETL), `storage.py` (PostgreSQL et Cassandra), `run.py` (exécution unique ou en boucle) |
| `backend/` | API FastAPI : `main.py`, `db.py` (pool de connexions), `queries.py`, `schemas.py` |
| `tests/` | Tests automatisés (pytest) |
| `k8s/` | Manifests Kubernetes (`00-namespace`, `10-postgres`, … `60-cassandra`, `70-prometheus`, `80-grafana`) |
| `docs/` | Documentation détaillée |
| `Jenkinsfile` | Pipeline CI/CD |
| `.env.example` | Modèle des variables d'environnement (jamais de `.env` réel dans Git) |

[À COMPLÉTER : chemin du dashboard Streamlit (`app.py`), nom du fichier Docker Compose et chemins des Dockerfile.]

## 3. Prérequis

| Pour… | Il faut… |
|---|---|
| Tout | Git, accès réseau aux API publiques Dott et Open-Meteo (aucune clé API nécessaire) |
| Lancement en local | Docker et Docker Compose (Docker Desktop sous Windows ou macOS) |
| Lancement sans conteneur | Python 3.12, accès à un PostgreSQL et à un Cassandra |
| Déploiement Kubernetes | Une machine Linux (VPS ou VM) avec **6 Go de RAM, 4 vCPU et 40 Go de disque**, accès SSH, compte Docker Hub |
| CI/CD | Jenkins et SonarQube (voir §13) ; SonarQube demande environ 2 à 3 Go de RAM |

Ressources indicatives : Cassandra ×3 est le composant le plus lourd (requêtes de 896 Mo et limites de 1 280 Mo par nœud). Éteignez ce que vous n'utilisez pas.

## 4. Démarrage rapide en local (Docker Compose)

```bash
git clone https://github.com/<utilisateur>/efrei-real-time-urban-mobility-starter.git
cd efrei-real-time-urban-mobility-starter
git checkout dev

cp .env.example .env
# Éditer .env : renseigner au minimum POSTGRES_PASSWORD (aucune valeur par défaut)

docker compose up -d --build
docker compose ps
```

Attendez que les services soient `healthy` ou `running`, puis lancez **une première ingestion** (sans elle, la base est vide et le dashboard n'affiche rien). Selon votre `docker-compose.yaml`, le pipeline est soit un service qui démarre tout seul, soit une commande à lancer à la main :

```bash
docker compose logs -f <service du pipeline>        # s'il tourne déjà
# ou, depuis votre poste (voir §5) :
python -m data_pipeline.run
```

[À COMPLÉTER : nom exact du service pipeline dans docker-compose.yaml et ports exposés si différents de ceux du §7.]

Pour tout arrêter : `docker compose down` (ajoutez `-v` pour supprimer aussi les volumes, donc **les données**).

## 5. Lancement sans conteneur (développement)

```bash
python3.12 -m venv .venv
source .venv/bin/activate            # Windows PowerShell : .venv\Scripts\Activate.ps1

pip install -r requirements.txt      # voir la note ci-dessous
cp .env.example .env                 # puis renseigner les variables (§6)
```

> **Note sur les dépendances.** Si `requirements.txt` ne contient pas tout ce qu'il faut, installez l'ensemble des bibliothèques utilisées par le code :
> `pip install requests python-dotenv pandas psycopg2-binary cassandra-driver fastapi uvicorn streamlit plotly pytest pytest-cov`

Dans trois terminaux (ou en arrière-plan) :

```bash
# 1. Pipeline : un cycle (collecte, ETL, écriture PostgreSQL et Cassandra)
python -m data_pipeline.run
#    ou en boucle (une ingestion toutes les 300 s par défaut, minimum 60 s)
python -m data_pipeline.run --loop --interval 300

# 2. API
uvicorn backend.main:app --port 8000

# 3. Dashboard
streamlit run <chemin>/app.py
```

Le pipeline renvoie un code de sortie : `0` succès, `1` collecte ou ETL en échec, `2` PostgreSQL en échec, `3` Cassandra en échec. En mode boucle, une erreur de cycle n'arrête pas la boucle ; `Ctrl+C` ou `SIGTERM` l'arrête proprement.

## 6. Variables d'environnement

Copiez `.env.example` vers `.env`. **Ne versionnez jamais `.env`** (il est dans `.gitignore`).

| Variable | Défaut | Rôle |
|---|---|---|
| `POSTGRES_HOST` | `localhost` | Hôte PostgreSQL |
| `POSTGRES_PORT` | `5432` | Port PostgreSQL |
| `POSTGRES_DB` | `mobility` | Base de données |
| `POSTGRES_USER` | `mobility` | Utilisateur |
| `POSTGRES_PASSWORD` | **aucun (obligatoire)** | Mot de passe ; l'application refuse de démarrer sans lui |
| `CASSANDRA_HOSTS` | `localhost` | Nœuds Cassandra, séparés par des virgules |
| `CASSANDRA_PORT` | `9042` | Port CQL |
| `CASSANDRA_KEYSPACE` | `mobility` | Keyspace des snapshots |
| `CASSANDRA_RF` | `1` | Facteur de réplication à la création du keyspace (**3 sur le cluster à 3 nœuds**) |
| `WEATHER_LATITUDE`, `WEATHER_LONGITUDE` | `48.8566`, `2.3522` | Point de mesure météo (Paris) |
| `INGEST_INTERVAL_SECONDS` | `300` | Intervalle d'ingestion en mode boucle (minimum appliqué : 60) |
| `LOG_LEVEL` | `INFO` | Niveau de journalisation |
| `API_URL` | `http://localhost:8000` | Adresse de l'API, utilisée par le dashboard |

Le keyspace n'est créé qu'une fois (`CREATE KEYSPACE IF NOT EXISTS`) : le `CASSANDRA_RF` de la première exécution fait foi. Pour changer de facteur de réplication ensuite, utilisez `ALTER KEYSPACE` (voir §10).

## 7. Utiliser l'application

Adresses par défaut en local :

| Service | URL |
|---|---|
| Dashboard Streamlit | http://localhost:8501 |
| API (documentation Swagger) | http://localhost:8000/docs |
| Santé de l'API | http://localhost:8000/health |

**Endpoints de l'API**

| Endpoint | Rôle |
|---|---|
| `GET /health` | État de l'API et de PostgreSQL ; 503 si la base est injoignable |
| `GET /kpis` | Total, disponibles, critiques (< 20 %), désactivés, réservés, moyennes |
| `GET /vehicles` | Véhicules filtrés, du niveau de batterie le plus bas au plus haut (`limit`) |
| `GET /vehicles/{bike_id}` | Fiche d'un véhicule ; 404 s'il n'existe pas |
| `GET /vehicle-types` | Types de véhicules présents |
| `GET /charts/battery-distribution`, `/charts/range-distribution`, `/charts/status`, `/charts/history` | Données des graphiques |

**Filtres communs** : `battery_min` (incluse), `battery_max` (**exclue**), `range_min_km`, `range_max_km` (exclue), `available` (`true` ou `false`), `vehicle_type`. Exemple, les véhicules à batterie critique :

```bash
curl "http://localhost:8000/kpis?battery_max=20"
curl "http://localhost:8000/vehicles?battery_max=20&limit=50"
```

**Dashboard** : indicateurs (total, disponibles, batterie moyenne, critiques, désactivés, réservés, autonomie moyenne), cinq graphiques, carte interactive de Paris (rouge < 20 %, orange 20 à 40 %, vert ≥ 40 %, fiche au clic), filtres, actualisation manuelle ou automatique (60 s) et date de dernière ingestion. Cochez **« Batterie critique uniquement (< 20 %) »** pour le cas d'usage principal. Les graphiques d'évolution demandent au moins deux ingestions.

## 8. Tests et couverture

```bash
pytest -q
pytest --cov --cov-report=term-missing      # [À COMPLÉTER : périmètre exact, ex. --cov=backend --cov=data_pipeline --cov=starter]
```

Les tests n'appellent aucune API externe (les réponses sont simulées). L'exigence est d'**au moins 80 % de couverture** sur le périmètre retenu, contrôlée par un Quality Gate SonarQube qui bloque le pipeline s'il échoue. [À COMPLÉTER : couverture obtenue et périmètre exclu.]

## 9. Déploiement sur Kubernetes (K3s)

Cette section décrit un déploiement sur une machine Linux dédiée (VPS ou VM). L'auteur l'a réalisé sur une VM Ubuntu Server sous VirtualBox. Le dossier `k8s/` contient tous les manifests ; la machine cible n'a besoin ni du code source ni de Docker Compose, car elle tire les images depuis Docker Hub.

### 9.1 Installer K3s

Sur la machine cible :

```bash
curl -sfL https://get.k3s.io | sh -          # option : ajouter  -s - --disable traefik  si vous n'utilisez pas d'Ingress
sudo k3s kubectl get nodes                    # le nœud doit être Ready

# Pour utiliser kubectl sans sudo
mkdir -p ~/.kube
sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config
sudo chown "$USER" ~/.kube/config
```

Avant d'appliquer quoi que ce soit, attendez que l'API soit prête :

```bash
kubectl get --raw=/readyz      # doit répondre : ok
```

### 9.2 Envoyer les manifests

Depuis votre poste (adaptez l'utilisateur, l'hôte et le port SSH) :

```bash
ssh <utilisateur>@<hôte> "mkdir -p ~/k8s"
scp k8s/*.yaml <utilisateur>@<hôte>:~/k8s/
```

### 9.3 Créer les Secrets (jamais dans Git)

Sur la machine cible :

```bash
kubectl apply -f ~/k8s/00-namespace.yaml
kubectl -n urban-mobility create secret generic app-secrets \
  --from-literal=POSTGRES_PASSWORD='<choisissez un mot de passe>'
```

[À COMPLÉTER : si `app-secrets` doit contenir d'autres clés que `POSTGRES_PASSWORD`, les lister ici.]

### 9.4 Appliquer et vérifier

```bash
kubectl apply -f ~/k8s/00-namespace.yaml
kubectl apply -f ~/k8s/
kubectl -n urban-mobility get pods,svc,pvc,endpoints
```

`kubectl apply -f` sur un dossier applique les fichiers dans l'ordre alphabétique : la numérotation (`00-`, `10-`, … `80-`) garantit que le namespace passe en premier. Le dossier contient aussi `70-prometheus.yaml` et `80-grafana.yaml` ; le Secret `grafana-admin` doit exister avant `80-grafana.yaml` (voir §11.1), sinon le pod Grafana reste en erreur jusqu'à sa création. Le premier démarrage télécharge les images et initialise PostgreSQL et Cassandra : comptez plusieurs minutes. Résultat attendu, tous en `Running 1/1` :

```
api-…           dashboard-…       pipeline-…
postgres-0      cassandra-0       cassandra-1      cassandra-2
```

`postgres-0` peut redémarrer une ou deux fois au premier démarrage à froid ; ce n'est pas anormal tant qu'il se stabilise.

Services exposés (NodePort) :

| Service | Port interne | NodePort | Adresse |
|---|---|---|---|
| `api` | 8000 | 30800 | `http://<IP de la machine>:30800/docs` |
| `dashboard` | 8501 | 30501 | `http://<IP de la machine>:30501` |
| `postgres` | 5432 | — | interne (ClusterIP) |
| `cassandra` | 7000, 9042 | — | interne (headless) |

Test de santé sur la machine cible : `curl -s http://localhost:30800/health` doit renvoyer un JSON avec `"status":"ok"` et `"database":"up"`. Le dashboard n'affiche des données qu'après la première ingestion du pod `pipeline` (environ cinq minutes).

### 9.5 Particularités

- **PostgreSQL** : StatefulSet, volume de 2 Gi (`local-path`), probes `pg_isready`, mot de passe lu depuis `app-secrets`.
- **Probes et ressources** définies sur tous les workloads ; les composants sans état sont des Deployments, ceux avec état des StatefulSets.
- **Pas de Docker Compose en production** : seuls les manifests comptent.

## 10. Cassandra : RF = 3 et niveaux de cohérence

### 10.1 Déploiement

`k8s/60-cassandra.yaml` crée un Service headless (`cassandra`, ports 7000 et 9042) et un StatefulSet de **3 réplicas** (image `cassandra:4.1`), avec un volume persistant de 2 Gi par pod, un tas Java réduit à 512 Mo et des probes TCP sur le port 9042. Les trois pods doivent être `Running`.

Vérifier la topologie :

```bash
kubectl -n urban-mobility exec cassandra-0 -- nodetool status
```

Résultat attendu : trois lignes `UN` (Up/Normal) dans `dc1`, `rack1`. Le démarrage de Cassandra est long (plusieurs minutes) : un nœud `DN` ou une commande qui ne répond pas au début est normal, relancez après 2 à 3 minutes.

### 10.2 Keyspace

Le pipeline crée le keyspace `mobility` (`SimpleStrategy`, facteur donné par `CASSANDRA_RF`, à positionner à `3` dans le Deployment du pipeline [À COMPLÉTER : confirmer la variable dans le manifest]). Il a ensuite été passé en `NetworkTopologyStrategy` :

```bash
kubectl -n urban-mobility exec cassandra-0 -- cqlsh -e \
  "ALTER KEYSPACE mobility WITH replication = {'class': 'NetworkTopologyStrategy', 'dc1': 3};"
kubectl -n urban-mobility exec cassandra-0 -- cqlsh -e "DESCRIBE KEYSPACE mobility"
```

Après un `ALTER` vers un RF plus élevé, lancez `nodetool repair` sur chaque nœud pour répliquer les données déjà présentes.

### 10.3 RF et niveau de cohérence

- **Facteur de réplication (RF)** : propriété du *keyspace*, nombre de copies de chaque donnée (ici 3).
- **Niveau de cohérence (CL)** : propriété de *chaque opération*, nombre de réplicas qui doivent répondre.

| Niveau | Réponses requises (RF = 3) | Pannes tolérées |
|---|---|---|
| `ONE` | 1 | 2 nœuds |
| `QUORUM` | 2 | 1 nœud |
| `ALL` | 3 | aucune |

Avec `QUORUM` en lecture et en écriture, R + W = 4 > 3 : la lecture voit toujours la dernière écriture.

### 10.4 Rejouer les cinq scénarios

Protocole d'exemple sur une table de test dédiée (ne touchez pas à `vehicle_snapshots`). Ouvrez cqlsh :

```bash
kubectl -n urban-mobility exec -it cassandra-0 -- cqlsh
```

```sql
CREATE TABLE IF NOT EXISTS mobility.cl_test (id int PRIMARY KEY, valeur text);

CONSISTENCY ONE;
INSERT INTO mobility.cl_test (id, valeur) VALUES (1, 'ecrit en ONE');
SELECT * FROM mobility.cl_test WHERE id = 1;

CONSISTENCY QUORUM;
INSERT INTO mobility.cl_test (id, valeur) VALUES (2, 'ecrit en QUORUM');
SELECT * FROM mobility.cl_test WHERE id = 2;

CONSISTENCY ALL;
INSERT INTO mobility.cl_test (id, valeur) VALUES (3, 'ecrit en ALL');
SELECT * FROM mobility.cl_test WHERE id = 3;
```

| Scénario | Action | Résultat attendu |
|---|---|---|
| **1. Cluster sain** | Opérations ci-dessus avec ONE, QUORUM, ALL | Tout réussit, données identiques |
| **2. Un nœud indisponible** | `kubectl -n urban-mobility scale statefulset/cassandra --replicas=2`, puis refaire les opérations | ONE et QUORUM réussissent, **ALL échoue** (`Unavailable`) |
| **3. Retour du nœud** | `kubectl -n urban-mobility scale statefulset/cassandra --replicas=3`, attendre trois `UN` dans `nodetool status`, relire les données | Nœud réintégré, données convergentes |
| **4. Deux nœuds indisponibles** | `--replicas=1`, puis refaire les opérations | **Seul ONE** réussit |
| **5. Cohérence** | Écrire en ONE alors que les autres nœuds sont arrêtés ; `nodetool pausehandoff` sur le nœud restant (ne pas rejouer les écritures manquées) ; ramener les nœuds ; lire en ONE, QUORUM, ALL | Lecture ONE possiblement vide (réplica en retard), QUORUM et ALL renvoient la ligne |

Les arrêts par `scale` retirent les pods par ordinal décroissant (`cassandra-2` d'abord) et **conservent les volumes** : les données reviennent avec le pod. Pensez à `nodetool resumehandoff` après le scénario 5. Les commandes et résultats réels de l'auteur sont dans `docs/cassandra.md`.

> Remarque : un `SELECT COUNT(*)` sur `vehicle_snapshots` expire (timeout). C'est normal : il parcourt toutes les partitions. Lisez plutôt un véhicule : `SELECT * FROM mobility.vehicle_snapshots WHERE bike_id = '<id>' LIMIT 5;`.

Les niveaux de cohérence ne remplacent pas une stratégie applicative de gestion des conflits : Cassandra départage deux écritures concurrentes par l'horodatage le plus récent. Ici, chaque snapshot a une clé propre (véhicule et instant d'ingestion) et n'est jamais réécrit.

## 11. Supervision : Prometheus et Grafana

Ils sont dans le namespace `monitoring` et sont distincts du dashboard métier : le dashboard répond à « où sont les vélos ? », Grafana à « les composants fonctionnent-ils ? ».

### 11.1 Déployer

```bash
# Secret du mot de passe administrateur de Grafana (jamais dans Git)
kubectl apply -f ~/k8s/70-prometheus.yaml
kubectl -n monitoring create secret generic grafana-admin \
  --from-literal=GF_SECURITY_ADMIN_PASSWORD='<choisissez un mot de passe>'
kubectl apply -f ~/k8s/80-grafana.yaml
kubectl -n monitoring get pods
```

Cinq pods en `Running 1/1` sont attendus : `prometheus`, `kube-state-metrics`, `node-exporter`, `blackbox-exporter`, `grafana`. Les manifests de ce dépôt supposent les noms de Services `api` (8000), `dashboard` (8501), `postgres` (5432) et `cassandra` (headless) dans `urban-mobility`.

### 11.2 Accéder aux interfaces

Aucun port n'est exposé. Sur la machine cible, deux terminaux :

```bash
kubectl -n monitoring port-forward --address 127.0.0.1 svc/prometheus 9090:9090
kubectl -n monitoring port-forward --address 127.0.0.1 svc/grafana 3001:3000
```

Depuis votre poste, un tunnel SSH :

```bash
ssh -L 9090:127.0.0.1:9090 -L 3001:127.0.0.1:3001 <utilisateur>@<hôte>
```

Prometheus : http://localhost:9090 (menu *Status → Targets*). Grafana : http://localhost:3001, compte `admin`, dashboard **« Supervision technique - Urban Mobility »**.

### 11.3 Lire les résultats

- Prometheus : 6 jobs et 10 cibles, toutes `UP` ; la requête `probe_success` renvoie 6 séries à `1` (3 nœuds Cassandra, PostgreSQL, API, dashboard).
- Grafana : à l'état sain, les quatre vignettes du haut affichent **0** pod non prêt, **3** nœuds Cassandra joignables, **3** réplicas prêts et **3** composants joignables.
- Test de panne : `kubectl -n urban-mobility scale statefulset/cassandra --replicas=2` ; après 30 à 60 s, les vignettes Cassandra passent à 2 et la courbe du nœud arrêté tombe à 0. Revenez à `--replicas=3` ensuite.

Choix assumés : Cassandra est supervisée par un test TCP sur le port 9042 (pas de métriques JMX internes) ; Prometheus n'a pas de volume persistant (rétention 6 h). Détails dans `docs/monitoring.md`.

## 12. Mise à jour et rollback

```bash
# Mettre à jour un workload avec une image précise
kubectl -n urban-mobility set image deploy/api <conteneur>=<compte>/urban-mobility-api:<tag>
kubectl -n urban-mobility rollout status deploy/api

# Retour arrière
kubectl -n urban-mobility rollout history deploy/api
kubectl -n urban-mobility rollout undo deploy/api                       # révision précédente
kubectl -n urban-mobility rollout undo deploy/api --to-revision=<N>     # révision précise
kubectl -n urban-mobility rollout status deploy/api
curl -s http://localhost:30800/health                                   # sur la machine cible
```

N'exécutez pas `undo` deux fois de suite : le second appel revient à la version que vous venez de quitter. Seuls les workloads sans état (API, dashboard) se rollbackent ainsi : les données de PostgreSQL et Cassandra sont dans des volumes persistants et ne sont pas annulées. Pour que le retour vers une image précédente soit possible, déployez avec un tag par commit plutôt que `latest`. Détails dans `docs/rollback.md`.

## 13. CI/CD : Jenkins, SonarQube, Docker Hub

### 13.1 Pipeline

Le `Jenkinsfile` suit les étapes du cahier des charges :

| Étape | Rôle |
|---|---|
| Checkout | Récupération du code depuis le fork GitHub, branche `dev` |
| Préparation | Installation des dépendances |
| Tests | pytest et rapport de couverture |
| Analyse qualité | SonarQube ; attente du Quality Gate ; **arrêt du pipeline s'il échoue** |
| Build Docker | Construction des images |
| Publication | Envoi sur Docker Hub, tag lié au commit |
| Déploiement | Mise à jour des workloads sur K3s par SSH (`kubectl set image`) |
| Vérification | `rollout status` et état des pods |

[À COMPLÉTER : indiquer quelles étapes sont réellement exécutées par le pipeline dans cette version du dépôt (en particulier Déploiement et Vérification).]

### 13.2 Installer SonarQube et Jenkins (sur le poste de CI)

```bash
# SonarQube (environ 2 à 3 Go de RAM). Sous Linux ou WSL2, une limite système est parfois nécessaire :
sudo sysctl -w vm.max_map_count=262144
docker run -d --name sonarqube -p 9000:9000 sonarqube:community
# Interface : http://localhost:9000  (identifiants initiaux admin / admin, à changer immédiatement)
```

Jenkins : l'auteur utilise une image personnalisée `ci-jenkins` (interface sur le port 8081) qui embarque le client Docker, Python, Git et SSH, et qui accède au démon Docker de l'hôte. [À COMPLÉTER : Dockerfile de l'image Jenkins et commande `docker run` exacte.]

### 13.3 Configuration à faire dans les interfaces

1. **SonarQube** : créer le projet, générer un jeton d'analyse, créer un **Quality Gate personnalisé** avec la condition « couverture ≥ 80 % » (le gate par défaut ne contrôle que le nouveau code) et l'associer au projet ; ajouter un **webhook** vers `http://<hôte Jenkins>/sonarqube-webhook/`.
2. **Jenkins** : déclarer le serveur SonarQube (*Manage Jenkins → System*) et créer les credentials ci-dessous.
3. Créer un job *Pipeline* pointant vers votre fork et la branche `dev`.

| Credential Jenkins | Type | Usage |
|---|---|---|
| [À COMPLÉTER : ID Docker Hub] | Nom d'utilisateur et mot de passe (ou jeton) | Publication des images |
| [À COMPLÉTER : ID SonarQube] | Texte secret | Analyse SonarQube |
| `vm-ssh` | Nom d'utilisateur SSH avec clé privée | Connexion à la machine cible |

**La clé privée SSH n'existe que dans ce credential** : jamais dans Git, ni dans une image, ni dans une capture. Depuis un conteneur Jenkins sous Docker Desktop, une VM dont le port SSH est redirigé (NAT) est joignable à `host.docker.internal:<port>`.

### 13.4 Images Docker Hub

Image de l'API : `pemabp/urban-mobility-api`. [À COMPLÉTER : images du dashboard et du pipeline, schéma de tags.] Les tags doivent être traçables (SHA court du commit ou version). Aucune image ne doit contenir de mot de passe, de jeton ou de `.env`.

## 14. Dépannage

| Symptôme | Cause probable | Que faire |
|---|---|---|
| `POSTGRES_PASSWORD` : `KeyError` au démarrage | Variable absente (volontairement sans défaut) | Renseigner `.env` ou le Secret `app-secrets` |
| Dashboard « API injoignable » | API arrêtée ou mauvaise `API_URL` | Vérifier `http://localhost:8000/health` et `API_URL` |
| Dashboard ou API vides | Aucune ingestion encore faite | Lancer `python -m data_pipeline.run` ; en Kubernetes, attendre le premier cycle du pod `pipeline` (~5 min) |
| Graphiques d'évolution absents | Moins de deux ingestions | Attendre un deuxième cycle |
| L'API répond 503 | PostgreSQL injoignable | Vérifier le pod ou conteneur PostgreSQL et les variables `POSTGRES_*` |
| `kubectl` : `TLS handshake timeout` ou `readyz` en échec | K3s encore en démarrage, ou machine trop lente | Attendre plusieurs minutes sans redémarrer ; voir ci-dessous |
| Pas de `kubectl` possible juste après un redémarrage de la VM | Démarrage à froid de K3s | Attendre que `kubectl get --raw=/readyz` renvoie `ok` |
| Un nœud Cassandra en `DN` ou une commande `nodetool` qui bloque | Démarrage lent de Cassandra | Attendre 2 à 3 minutes, relancer `nodetool status` |
| `SELECT COUNT(*)` : timeout | Parcours complet de la table | Normal ; lire une partition à la place |
| `port-forward` : `address already in use` | Un autre processus utilise ce port | Choisir un autre port local (`3001:3000`, etc.) ou arrêter l'ancien port-forward |
| SonarQube s'arrête (code 137) ou ne démarre pas | Mémoire insuffisante, ou `vm.max_map_count` trop bas | Libérer de la RAM, appliquer `sysctl -w vm.max_map_count=262144` |
| Dashboard Grafana sans données | Prometheus pas encore à jour | Attendre 30 à 60 s, vérifier *Status → Targets* |

**Cas particulier : VirtualBox et hyperviseur Windows.** Sur un poste Windows où l'hyperviseur est actif (requis par Docker Desktop et WSL2), VirtualBox s'exécute en mode dégradé : K3s dans la VM peut devenir extrêmement lent (charge système très élevée, `kubectl` qui expire). Le problème est détaillé dans `docs/limites-ressources.md`. Sur un VPS ou un serveur dédié, il n'existe pas.

## 15. Sécurité

- **Aucun secret dans Git, les images ou les logs.** `.env` et `.env.*` sont ignorés (sauf `.env.example`).
- Mot de passe PostgreSQL : Secret Kubernetes `app-secrets` (ou `.env` en local). Mot de passe Grafana : Secret `grafana-admin`. Jetons Docker Hub et SonarQube et clé SSH : credentials Jenkins.
- Le code lit `POSTGRES_PASSWORD` sans valeur par défaut. Les erreurs de base renvoient un 503 générique, sans détail interne.
- Les interfaces de supervision ne sont pas exposées : accès par `port-forward` et tunnel SSH.
- Les Secrets Kubernetes se créent à la main avec `kubectl create secret` ; ne les ajoutez à aucun manifest versionné.

## 16. Documentation du dépôt

| Fichier | Contenu |
|---|---|
| `docs/Livrable_Urban_Mobility_Intelligence.docx` | Document de livraison complet : architecture, tests, pipeline, Cassandra, monitoring, rollback, preuves |
| `docs/cassandra.md` | Configuration RF = 3 et résultats des cinq scénarios |
| `docs/monitoring.md` | Prometheus et Grafana |
| `docs/rollback.md` | Mise à jour et retour arrière |
| `docs/limites-ressources.md` | Contraintes de ressources et incident d'hyperviseur |

Les données proviennent des flux publics de Dott (GBFS, Paris) et d'Open-Meteo.
