# Intégration continue : outils et prérequis

## Poste de dev (Windows + WSL2)

Plafonnement de la RAM de WSL2 : fichier `C:\Users\<UTILISATEUR>\.wslconfig`
(hors dépôt, propre à chaque machine) :

    [wsl2]
    memory=8GB
    processors=4
    swap=2GB

Appliquer (PowerShell) : `& "$env:SystemRoot\System32\wsl.exe" --shutdown`, puis relancer Docker Desktop.

## Lancer Jenkins et SonarQube

    docker compose -f ci/docker-compose.ci.yaml up -d --build

- Jenkins : http://localhost:8081 (port 8080 interne)
- SonarQube : http://localhost:9000
- Prérequis SonarQube (perdu à chaque `wsl --shutdown`) :
  `wsl.exe -d docker-desktop sysctl -w vm.max_map_count=524288`

## Choix et limites

- Jenkins tourne en root et monte le socket Docker : acceptable en dev local, à ne pas reproduire en production.
- Les secrets (Docker Hub, token Sonar) sont dans les Credentials Jenkins, jamais dans Git.
