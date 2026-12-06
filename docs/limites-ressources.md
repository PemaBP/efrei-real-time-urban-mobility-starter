# Limites de ressources et contraintes d'infrastructure

## Contexte

Le projet tourne sur un seul PC portable (Windows, 16 Go de RAM, pas de cloud) :

- **Poste de dev et CI** : Docker Desktop (WSL2) héberge Jenkins et SonarQube.
- **Cible de déploiement** : une VM Ubuntu Server 24.04 sous VirtualBox (6 Go de RAM, 4 vCPU, 40 Go de disque) qui héberge K3s, l'application, Cassandra ×3, PostgreSQL, Prometheus et Grafana. Ce choix de déploiement sur machine virtuelle a été validé par l'enseignant.
- La RAM disponible dans la VM est d'environ 1,7 Go une fois tous les pods lancés.

## Mesures prises

- Heap Cassandra réduit (512 Mo par nœud), `requests` et `limits` sur tous les pods.
- Prometheus et Grafana en manifests simples, pas de kube-prometheus-stack ; Cassandra supervisée en TCP plutôt qu'en JMX.
- SonarQube arrêté hors des analyses, et pipeline d'ingestion suspendu pendant certaines phases de test.
- La VM n'est allumée que pour les phases qui en ont besoin.

## Incompatibilité constatée : hyperviseur Windows et VirtualBox

**Symptôme.** Après un arrêt de la VM, K3s ne devenait jamais prêt : `readyz` en échec, `TLS handshake timeout`, charge de la VM proche de 50 sur 4 vCPU avec 66 à 90 % de temps CPU noyau, et des requêtes SQL sur la base de K3s (SQLite via kine, 5 Mo) qui prenaient 1 à 5,7 secondes. Les mesures écartaient le disque (9 Mo/s en écriture synchronisée), la RAM (swap à 0) et l'horloge.

**Cause probable.** `HypervisorPresent` valait `True` sur l'hôte : l'hyperviseur Windows tournait sous VirtualBox, qui s'exécute alors en mode dégradé, bien plus lent. Cet hyperviseur est exigé par Docker Desktop et WSL2, et il est aussi imposé par la sécurité basée sur la virtualisation (VBS, « Intégrité de la mémoire »), qui restait active malgré `bcdedit /set hypervisorlaunchtype off`.

**Contournement.** Désactivation de la VBS (clés de registre `DeviceGuard`, `bcdedit /set vsmlaunchtype off`) et de la fonctionnalité Windows « Plateforme de machine virtuelle », puis redémarrage du poste. K3s est ensuite devenu opérationnel et les 8 pods applicatifs ont redémarré normalement. *(À compléter après vérification : `HypervisorPresent` = `False`.)*

**Conséquence.** Tant que l'hyperviseur est coupé, Docker Desktop, WSL2, Jenkins et SonarQube ne démarrent pas. Il faut donc alterner : VM rapide pour démontrer le cluster, hyperviseur actif pour exécuter Jenkins et SonarQube. Les deux ne peuvent pas tourner ensemble sur ce poste.

**Pour la reproductibilité.** Sur un serveur dédié ou un VPS, cette contrainte disparaît : Jenkins, SonarQube et le cluster peuvent coexister, et K3s démarre sans ce ralentissement.

## Enseignements

- Un démarrage à froid de K3s sur ressources contraintes peut prendre plusieurs minutes ; les probes et les délais du pipeline de déploiement doivent le tolérer.
- Un `kubectl` qui expire n'indique pas forcément un cluster cassé : le journal de K3s (`journalctl -u k3s`) et les mesures `vmstat` / `uptime` permettent de situer le goulot (CPU, disque ou mémoire).
