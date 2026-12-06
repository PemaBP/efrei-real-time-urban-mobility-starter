# Supervision technique : Prometheus et Grafana

## Rôle et différence avec le dashboard métier

| | Dashboard métier (Streamlit) | Supervision technique (Grafana) |
|---|---|---|
| Question posée | « Où sont les vélos, quelle est leur batterie ? » | « Les composants fonctionnent-ils, avec quelles ressources ? » |
| Données | Véhicules Dott et météo, lues via l'API FastAPI | Métriques techniques : pods, conteneurs, VM, joignabilité |
| Public | Utilisateur métier | Exploitant / DevOps |

Les deux sont indépendants : la supervision continue de fonctionner si l'application est en panne, et c'est son but.

## Architecture (namespace `monitoring`)

Manifests : `k8s/70-prometheus.yaml` et `k8s/80-grafana.yaml`.

| Composant | Image | Rôle |
|---|---|---|
| Prometheus | `prom/prometheus:v2.55.1` | Collecte (scrape toutes les 15 s) et stockage, rétention 6 h |
| kube-state-metrics | `registry.k8s.io/kube-state-metrics/kube-state-metrics:v2.13.0` | État des objets Kubernetes (pods prêts, réplicas, redémarrages) |
| node-exporter | `prom/node-exporter:v1.8.2` | CPU, RAM et disque de la VM |
| cAdvisor | intégré à K3s | CPU et RAM par conteneur, lus via l'API server |
| blackbox-exporter | `prom/blackbox-exporter:v0.25.0` | Tests TCP et HTTP de joignabilité (`probe_success` = 1 ou 0) |
| Grafana | `grafana/grafana:11.3.1` | Visualisation, datasource et dashboard provisionnés par ConfigMap |

Prometheus compte **6 jobs et 10 cibles**, toutes `UP` lors de la validation : `prometheus`, `kube-state-metrics`, `node-exporter`, `cadvisor`, `probe-tcp` (3 nœuds Cassandra et PostgreSQL), `probe-http` (`/health` de l'API et du dashboard).

## Choix techniques

- **Manifests simples plutôt que kube-prometheus-stack** : la VM n'a que 5,4 Go de RAM. Chaque composant est plafonné par des `limits`.
- **Cassandra supervisée par test TCP (port 9042)** et non par l'exporter JMX, qui aurait coûté environ 150 Mo par nœud. Cela détecte une instance injoignable, mais pas les métriques internes (latences, compactions). C'est une limite assumée.
- **Prometheus sans volume persistant** (`emptyDir`) : la rétention est courte (6 h) et la démonstration n'en demande pas plus. Un redémarrage du pod efface l'historique.
- **Mot de passe Grafana dans un Secret** `grafana-admin`, créé à la main avec `kubectl create secret` et jamais versionné.

## Accès

Aucun port n'est exposé : l'accès passe par `kubectl port-forward` sur la VM, puis un tunnel SSH depuis le poste.

```bash
# Sur la VM
kubectl -n monitoring port-forward --address 127.0.0.1 svc/prometheus 9090:9090
kubectl -n monitoring port-forward --address 127.0.0.1 svc/grafana 3001:3000
```

```powershell
# Sur le poste (fenêtre séparée)
ssh -L 9090:127.0.0.1:9090 -L 3001:127.0.0.1:3001 <utilisateur>@192.168.56.101
```

Prometheus : http://localhost:9090 (Status → Targets). Grafana : http://localhost:3001, compte `admin`, dashboard « Supervision technique - Urban Mobility ».

## Dashboard « Supervision technique - Urban Mobility » (10 panneaux)

- **Vignettes** : pods non prêts (alerte rouge à partir de 1), nœuds Cassandra joignables sur 3, réplicas Cassandra prêts, composants API, dashboard et PostgreSQL joignables.
- **Séries** : joignabilité de chaque composant, redémarrages des conteneurs, RAM et CPU de la VM, mémoire et CPU par pod.

## Détecter une panne

Test réalisé : `kubectl -n urban-mobility scale statefulset/cassandra --replicas=2`, puis retour à 3.

- Les vignettes « Nœuds Cassandra joignables » et « Réplicas prêts » passent de 3 à 2, et la courbe du nœud arrêté tombe à 0.
- Le panneau « Pods non prêts » ne bouge pas : un pod supprimé n'existe plus, il n'est donc pas « non prêt ». C'est pour cela que les vignettes Cassandra reposent sur la joignabilité TCP et les réplicas prêts.
- Un pod qui existe mais échoue à ses probes, lui, incrémente « Pods non prêts ».
- Une dérive des ressources se lit sur les panneaux RAM, CPU et mémoire par pod.

Captures : `09_grafana_dashboard.png`, `09_grafana_cassandra_down.png`, `09_grafana_cassandra_back.png`, `09_prometheus_targets_up.png`, `09_prometheus_probe_success.png`, `09_pods_monitoring.png`.
