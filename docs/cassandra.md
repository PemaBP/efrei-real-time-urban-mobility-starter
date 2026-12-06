# Cassandra : réplication RF=3 et cohérence

## 1. Rôle de Cassandra dans le projet

PostgreSQL stocke l'état courant (dernier instantané de chaque véhicule) et les agrégats par ingestion.
Cassandra conserve l'historique : un snapshot par véhicule et par ingestion, jamais écrasé.
Table `mobility.vehicle_snapshots`, clé primaire `((bike_id), ingested_at)` avec `CLUSTERING ORDER BY (ingested_at DESC)` :
une partition par véhicule, les snapshots triés du plus récent au plus ancien. Ce modèle est conçu pour lire l'historique d'un véhicule.

Alimentation : le pipeline (`data_pipeline.run --loop`, un cycle toutes les 300 s) écrit dans PostgreSQL puis dans Cassandra.
Chaque base est tentée séparément : la panne de l'une ne bloque pas l'autre.

## 2. Déploiement Kubernetes

Fichier : `k8s/60-cassandra.yaml`.

- **StatefulSet de 3 réplicas** (`cassandra-0/1/2`), démarrage ordonné (`OrderedReady`) : un nœud rejoint l'anneau à la fois.
- **Service headless** (`clusterIP: None`) : DNS stable par pod (`cassandra-0.cassandra.urban-mobility.svc.cluster.local`), nécessaire au gossip.
- **Stockage persistant** : un PVC de 2 Gi (`local-path`) par pod via `volumeClaimTemplates`.
- Image `cassandra:4.1`, heap limité (`MAX_HEAP_SIZE=512M`, `HEAP_NEWSIZE=128M`) pour tenir dans la VM de 5,3 Go.
- Snitch `GossipingPropertyFileSnitch`, datacenter `dc1`, rack `rack1`, seed `cassandra-0`.
- `securityContext` non-root (UID 999) : même contournement que PostgreSQL (boucle de l'entrypoint `gosu` sur cette VM).
- Probes `tcpSocket` sur 9042 (le port CQL ne s'ouvre qu'une fois le nœud dans l'anneau).
- Requests 896 Mi / limits 1280 Mi par nœud.

## 3. Keyspace et facteur de réplication

```sql
ALTER KEYSPACE mobility WITH replication = {'class': 'NetworkTopologyStrategy', 'dc1': 3};
```

Le keyspace a d'abord été créé automatiquement par le pipeline (`init_cassandra`) en `SimpleStrategy` avec RF=3
(variable `CASSANDRA_RF` du ConfigMap), dès que Cassandra a répondu. Il a ensuite été migré vers
`NetworkTopologyStrategy` (recommandée : elle tient compte des datacenters). Le RF est resté à 3, donc aucun mouvement de données.

### Vérifications

- `nodetool status` : 3 nœuds `UN` dans `dc1`/`rack1`, 100 % effectif chacun (chaque nœud porte une copie de toutes les données).
- `nodetool getendpoints mobility test_consistency 1` : 3 adresses IP distinctes (10.42.0.19, .21, .23), donc la ligne est répliquée sur 3 nœuds.

## 4. RF et niveau de cohérence (CL)

- **RF (facteur de réplication)** : nombre de copies de chaque donnée. Fixé par keyspace.
- **CL (niveau de cohérence)** : nombre de réplicas qui doivent répondre pour valider une opération. Choisi à chaque requête.
  Avec RF=3 : ONE = 1 réplica, QUORUM = 2 (majorité), ALL = 3.
- L'écriture est toujours envoyée aux 3 réplicas ; le CL fixe seulement combien d'acquittements le coordinateur attend.
- Règle de lecture de sa propre écriture : R + W > RF (ex. QUORUM + QUORUM : 2 + 2 > 3).
- Le CL ne remplace pas une stratégie applicative de gestion des conflits.

## 5. Scénarios de test (réellement exécutés)

Table de test : `mobility.test_consistency (id int PRIMARY KEY, valeur text)`.
Commandes lancées avec `kubectl exec cassandra-N -- cqlsh -e "CONSISTENCY <CL> ..."`.

### Scénario 1 : cluster sain (3 UN)

| Commande | CL | Résultat | Interprétation |
|---|---|---|---|
| INSERT + SELECT id=10 | ONE | OK | 1 réplica suffit |
| INSERT + SELECT id=11 | QUORUM | OK | 2 réponses sur 3 |
| INSERT + SELECT id=12 | ALL | OK | 3 réponses sur 3 |
| SELECT id IN (10,11,12), depuis cassandra-1 | ALL | 3 lignes | chaque ligne est bien sur les 3 réplicas |

Remarque : `SyntaxException ... input ';'` provient de `CONSISTENCY ...;` (commande cqlsh suivie d'un `;`), sans effet sur les requêtes.
Ensuite `CONSISTENCY` est utilisé sans point-virgule.

### Scénario 2 : un nœud indisponible (cassandra-2 arrêté, état 2 UN + 1 DN)

Arrêt : `kubectl scale statefulset/cassandra --replicas=2` (les PVC sont conservés).

| Commande | CL | Résultat | Interprétation |
|---|---|---|---|
| INSERT/SELECT id=20 | ONE | OK | 1 réplica suffit |
| INSERT/SELECT id=21 | QUORUM | OK | 2 réplicas up = majorité atteinte |
| INSERT id=22 | ALL | `Unavailable` (required 3, alive 2) | ALL exige les 3 réplicas : refus avant écriture |

Compromis : ALL sacrifie la disponibilité pour la cohérence stricte.

### Scénario 3 : retour du nœud

Redémarrage : `scale --replicas=3`. Le nœud revient en `UN`, même Host ID (grâce au PVC), IP passée de 10.42.0.23 à 10.42.0.24 :
Cassandra identifie un nœud par son Host ID, pas par son IP.

| Commande | CL | Résultat | Interprétation |
|---|---|---|---|
| SELECT id IN (20,21), depuis cassandra-2 | ALL | 2 lignes | le nœud a rattrapé les écritures manquées (hinted handoff et/ou read repair, non distinguable ici) |
| SELECT id=22 | ONE | 0 ligne | l'écriture en ALL avait été refusée, rien n'a été appliqué |

### Scénario 4 : deux nœuds indisponibles (1 UN + 2 DN)

Arrêt : `scale --replicas=1`.

| Commande | CL | Résultat | Interprétation |
|---|---|---|---|
| INSERT/SELECT id=30 | ONE | OK | un seul réplica suffit |
| INSERT id=31 | QUORUM | `Unavailable` (required 2, alive 1) | pas de majorité |
| INSERT id=32 | ALL | `Unavailable` (required 3, alive 1) | 3 réponses impossibles |

ONE est le plus disponible mais aussi le moins sûr : une seule copie à jour.

### Scénario 5 : cohérence après écritures à différents niveaux

Protocole : 2 nœuds éteints, écriture de la ligne 50 en ONE (seul cassandra-0 la reçoit), `nodetool pausehandoff` sur cassandra-0
pour empêcher le rejeu immédiat des hints, remontée à 3 nœuds, puis lectures depuis cassandra-2.

| Étape | Commande | CL | État des nœuds | Résultat | Interprétation |
|---|---|---|---|---|---|
| 1 | INSERT + SELECT id=50 (depuis cassandra-0) | ONE | 1 UN + 2 DN | OK : 1 ligne (`v1_ecrit_en_ONE`) | écriture acquittée, seul cassandra-0 possède la donnée |
| 2 | `nodetool pausehandoff` + `scale --replicas=3` | / | 3 UN | nœuds remontés | rejeu des hints suspendu sur cassandra-0 |
| 3 | SELECT id=50 (depuis cassandra-2) | ONE | 3 UN | **0 ligne** | le réplica interrogé n'avait pas encore la donnée : cohérence à terme |
| 4 | SELECT id=50 (depuis cassandra-2) | QUORUM | 3 UN | 1 ligne (`v1_ecrit_en_ONE`) | au moins un des 2 réplicas interrogés avait la donnée, la version la plus récente est retenue |
| 5 | `resumehandoff`, puis SELECT id=50 (depuis cassandra-1) | ALL | 3 UN | 1 ligne | les 3 réplicas sont cohérents |


Lecture du résultat :
- Une écriture ONE acquittée n'est pas forcément visible par une lecture ONE immédiate (R + W = 1 + 1 < RF).
- Le QUORUM de lecture a vu la donnée parce qu'il a interrogé cassandra-0. ONE en écriture + QUORUM en lecture ne la garantit pas (1 + 2 = 3, pas > 3) :
  c'est une observation, pas une garantie. La garantie vient de QUORUM en écriture et en lecture (2 + 2 > 3).
- La convergence finale vient du read repair et/ou du rejeu des hints ; les deux n'ont pas été isolés.

## 6. Vérification de l'alimentation par le pipeline

- Logs : `Cassandra : 4995 snapshots écrits` à chaque cycle.
- Lecture ciblée par clé de partition (`WHERE bike_id = '...'`, QUORUM, depuis cassandra-1) : 11 snapshots pour un véhicule, triés du plus récent au plus ancien.
- `SELECT COUNT(*)` sur la table entière : `ReadTimeout` (QUORUM, 1 réponse sur 2). C'est un anti-pattern Cassandra
  (parcours de toutes les partitions) aggravé par une VM chargée, ce n'est pas une panne du cluster. On utilise des lectures ciblées.

## 7. Limites connues

- 3 nœuds sur un seul serveur (une VM) : pas de tolérance à la panne de la machine, seulement à celle d'un pod.
- Un seul datacenter et un seul rack.
- Heap réduit (512 Mo) à cause de la RAM disponible.
- Si le cluster est recréé de zéro, le pipeline recrée le keyspace en `SimpleStrategy` (RF=3) : refaire l'`ALTER KEYSPACE` ci-dessus.