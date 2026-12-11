# CI/CD et environnements en ligne

Ce document détaille la chaîne d'intégration et de livraison du projet. Le rapport n'en garde qu'un résumé
(sections 10.3 et E1). La mise en place du serveur est décrite dans [`VPS_SETUP.md`](VPS_SETUP.md).

## 1. Trois environnements

| | Staging | Prod Compose | Prod Kubernetes |
|---|---|---|---|
| URL | `ai-jobs-staging.calixteair.fr` (accès par identifiant) | `ai-jobs.calixteair.fr` | `ai-jobs-k8s.calixteair.fr` |
| Déclencheur | Fusion signée dans `dev` (automatique) | Tag `vX.Y.Z` signé (automatique) | `deploy.sh vX.Y.Z` (manuel) |
| Rôle | Voir chaque changement en conditions réelles | Version stable | La même version sous Kubernetes ([`KUBERNETES.md`](KUBERNETES.md)) |

Ces environnements ne servent qu'à l'équipe : la stack locale (`docker compose up`) n'en dépend pas.

## 2. Chaîne de livraison

```mermaid
flowchart LR
    pr["Pull request"] -->|"tests seuls,<br/>sans identifiant"| ci{{"Jenkins"}}
    ci -->|"fusion signée dans dev"| imgs["Images testées<br/>registre Harbor"]
    imgs --> staging["Staging"]
    dev["dev"] -->|"PR de release<br/>1 approbation"| main["main"]
    main -->|"tag vX.Y.Z signé"| prod["Prod Compose"]
    main -.->|"deploy.sh vX.Y.Z"| k8s["Prod Kubernetes"]
```

- **Images construites une seule fois** par la CI et publiées sur un registre privé (Harbor), avec un tag par
  commit : le serveur déploie exactement l'image testée, et revenir en arrière revient à redéployer le tag précédent.
- **Signatures vérifiées sur le serveur.** Seul un commit signé par le bot de revue ou par le responsable devops
  part en staging, et seul un tag signé part en production. C'est `stack-sync`, sur le serveur, qui vérifie la
  signature avant de déployer : un compte GitHub ou Jenkins compromis ne suffit pas à mettre du code en production.
  Une fusion faite avec le bouton de GitHub n'est donc pas déployée.
- **Secrets dans OpenBao.** Mots de passe de la base et clé OpenRouter ne passent ni par le dépôt ni par Jenkins ;
  ils sont écrits dans un fichier en mémoire au démarrage de la stack.
- **Isolation des environnements** (conteneurs, réseau, volume, secrets, compte de déploiement) et **retour arrière
  automatique** si le contrôle de santé de l'URL publique échoue après un déploiement.

Un audit final des secrets (gitleaks sur tout l'historique, `.env.example`, manifests, preuves) n'a trouvé aucune fuite.

## 3. Pipeline Jenkins

Chaque pull request est testée par Jenkins (`Jenkinsfile`). Le résultat s'affiche sur la PR et bloque la fusion
s'il est rouge (check `continuous-integration/jenkins/pr-merge` obligatoire sur `dev` et `main`).

| Étape | Quand |
|---|---|
| Lint, tests unitaires avec couverture, tests d'intégration MySQL + T7 | Toujours |
| Smoke tests T1 à T5 (avec et sans IA) | Toujours |
| Scan de secrets (gitleaks) | Toujours |
| Reconstruction T8 | `dev`, `main`, tags |
| Test IA de bout en bout ([`IA.md`](IA.md)) | `dev`, `main`, PR touchant l'IA |
| Images + scan de vulnérabilités (Trivy) | `dev`, `main` |
| Publication et déploiement | `dev`, tags |

- **Les builds de PR tournent sans aucun identifiant** : une PR malveillante peut exécuter du code dans la CI,
  mais ne peut ni publier d'image ni déployer.
- **Isolation des builds** : les tests tournent dans un Docker dédié à la CI, et chaque build a ses propres noms
  de conteneurs, ports et images (`COMPOSE_PROJECT_NAME`, `IMAGE_TAG`) : deux builds simultanés ne peuvent pas
  se supprimer leurs données.
- **T8 n'est pas lancé sur les PR** : sans cache, il ajoute environ une minute et demie, alors que les smoke tests
  prouvent déjà T1. Il tourne là où l'on livre.
- **Couverture** : `make test` mesure la couverture de `app/`, `gateway/` et `pipeline/` (pytest-cov) et échoue
  sous 90 % ; le rapport `coverage.xml` est archivé par Jenkins (97 % à la v1.2.0).

## 4. Difficultés rencontrées

| Problème | Cause | Solution |
|---|---|---|
| Builds de CI simultanés qui se gênaient | Même nom de projet Compose, mêmes ports, mêmes étiquettes d'image | Nom de projet, ports et `IMAGE_TAG` propres à chaque exécuteur |
| Dashboard bloqué sur « Please wait… » en ligne | Streamlit utilise des WebSockets, non relayés par défaut par le reverse proxy | Support WebSocket activé sur le proxy |
| Pool d'adresses Docker épuisé sur le serveur, à la release v1.1.0 | Les nombreux réseaux du serveur avaient consommé toutes les plages automatiques de Docker | Plages élargies (`default-address-pools`) et `live-restore` activé, pour redémarrer le démon Docker sans arrêter les conteneurs : aucune coupure |
| Fusion de release bloquée après approbation | Règle « main : admin seul » du dépôt | Fusion de la PR de release par l'administrateur, après approbation d'un autre membre et CI verte |
