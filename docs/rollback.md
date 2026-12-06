# Mise à jour et retour à une version précédente

## Principe

Un Deployment Kubernetes conserve l'historique de ses révisions (un ReplicaSet par version du modèle de pod). Une mise à jour crée une nouvelle révision, et `rollout undo` remet la précédente. Avec un seul réplica, l'ancienne version reste active tant que la nouvelle n'est pas prête.

## Mise à jour

Le pipeline Jenkins publie l'image sur Docker Hub avec un tag lié au commit, puis met à jour le workload :

```bash
kubectl -n urban-mobility set image deploy/api <conteneur>=<compte>/urban-mobility-api:<commit>
kubectl -n urban-mobility rollout status deploy/api
```

Le tag par commit rend chaque révision traçable jusqu'au code qui l'a produite. Un tag `latest` ne le permet pas, car il ne dit pas quel code tourne.

## Retour arrière

```bash
kubectl -n urban-mobility rollout history deploy/api       # lister les révisions
kubectl -n urban-mobility rollout undo deploy/api          # revenir à la précédente
kubectl -n urban-mobility rollout undo deploy/api --to-revision=<N>   # ou à une révision précise
kubectl -n urban-mobility rollout status deploy/api
curl -s http://localhost:30800/health                      # vérifier l'API (sur la VM)
```

N'exécute pas `undo` deux fois de suite : le second appel rebascule vers la version quittée.

## Test réalisé

1. Historique initial : une seule révision (1).
2. `kubectl -n urban-mobility set env deploy/api DEPLOY_NOTE=test-rollback` : révision 2, déploiement réussi.
3. `kubectl -n urban-mobility rollout undo deploy/api` : retour à la configuration d'origine, déploiement réussi.
4. Historique final : révisions 2 et 3. La révision 1 a été renumérotée 3 par Kubernetes, ce qui est normal. Le pod actif appartient au même ReplicaSet (`api-646b4c59c4`) qu'avant le test.

Capture : `08_rollback_api.png`.

## Points d'attention

- Le test a modifié une variable d'environnement et non l'image. Il prouve le mécanisme de rollback sur le Deployment. Un retour vers une image précédente demande que les révisions portent des tags distincts (un par commit).
- Kubernetes signale que le Deployment a été créé par `kubectl apply` : un `undo` ne met pas à jour l'annotation `last-applied-configuration`. Un `kubectl apply` ultérieur du manifeste resynchronise l'état, il n'y a donc pas de risque pour la livraison.
- Seuls les workloads sans état (API, dashboard) se rollbackent ainsi. Les données (PostgreSQL, Cassandra) vivent dans des volumes persistants et ne sont pas annulées par un `undo`.
