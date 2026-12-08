# Mise en place VPS — environnements staging & production

> Cible : VPS `calixteair.fr` (Debian 13, Docker, NPM, OpenBao, Harbor `registry.calixteair.fr`).
> Principe : **même modèle que les autres projets du VPS** (kalidoku, assistant, portfolio, DevSecVault) :
> images sur Harbor, secrets dans OpenBao, production déployée seulement depuis un **tag signé**.
> Mis à jour le 2026-11-05 (passage de GHCR et de l'approbation Jenkins à Harbor et `stack-sync`).

## 1. Vue d'ensemble

```
Jenkins (jenkins.calixteair.fr)                       VPS calixteair.fr (SSH :5485)
───────────────────────────────                       ─────────────────────────────
merge signé dans dev ─► tests ─► Harbor :app-sha-*, :db-sha-* ─► ssh ci-ai-jobs-staging ─► stack-sync ai-jobs-staging <commit>
push main ─► tests ─► Harbor :app-latest, :db-latest      (pas de déploiement)
tag vX.Y.Z signé ─► tests ─► Harbor :vX.Y.Z-app, :vX.Y.Z-db ─► ssh ci-ai-jobs ─► stack-sync ai-jobs vX.Y.Z

stack-sync ai-jobs vX.Y.Z (root, code fixe dans vps-soc-config) :
  1. récupère le dépôt lui-même (clé de déploiement en lecture seule)
  2. vérifie que le tag est signé par Calixteair et que son commit est sur main
  3. vérifie deploy/prod/compose.yaml et agent.hcl contre sa politique, épingle les images vX.Y.Z-*
  4. sauvegarde, installe, bao-deploy.sh ai-jobs, contrôle de santé, retour arrière si échec

Navigateur ─► NPM (:443, réseau nginx-reverse-proxy) ─► ai-jobs[-staging]-app:8501 ─► ai-jobs[-staging]-db:3306
                                                         └─► gateway:8000 ─► Ollama du PC (tailnet 100.64.0.1:11434)
                                                                          └─► sinon OpenRouter (HTTPS)
```

| | Staging | Production |
|---|---|---|
| Déclencheur | commit sur `dev` signé par le bot de review ou Calixteair | tag `vX.Y.Z` signé par Calixteair (commit sur `main`) |
| Stack / dossier | `projects/ai-jobs-staging/` | `projects/ai-jobs/` |
| Fichiers du dépôt | `deploy/staging/` (installés par `stack-sync`, mode commit) | `deploy/prod/` (installés par `stack-sync`) |
| Utilisateur CI | `ci-ai-jobs-staging` | `ci-ai-jobs` |
| Images | `:app-sha-<commit>`, `:db-sha-<commit>`, `:gateway-sha-<commit>` (épinglées par `stack-sync`) | `:vX.Y.Z-app`, `:vX.Y.Z-db`, `:vX.Y.Z-gateway` (immuables) |
| Secrets OpenBao | `secret/ai-jobs/staging/mysql`, `.../staging/llm` | `secret/ai-jobs/prod/mysql`, `.../prod/llm` |
| URL | `ai-jobs-staging.calixteair.fr` (basic auth) | `ai-jobs.calixteair.fr` |

Isolation : chaque environnement a ses propres conteneurs, réseau interne, volume MySQL, secrets, clé SSH et utilisateur CI. Une clé CI compromise ne peut redéployer **que** son environnement ; celle de la prod ne peut déployer qu'un tag existant **signé**.

## 2. Images

Trois images dans le projet Harbor `ai-jobs` (`registry.calixteair.fr/ai-jobs/ai-jobs`), distinguées par un préfixe de tag :
- `app-*` : Streamlit (`Dockerfile`) ;
- `db-*` : `FROM mysql:8.4` + scripts d'initialisation (`database/Dockerfile`). `bao-deploy.sh` ne copie aucun fichier : les scripts d'init voyagent dans l'image ;
- `gateway-*` : gateway LLM (`gateway/Dockerfile`).

Chaque commit publié a aussi ses images `:<préfixe>-sha-<commit>`. Le `compose.yaml` du correcteur garde `build:` : il ne dépend pas du VPS.

## 3. Choix techniques

### 3.1 Fichiers de déploiement

- `deploy/prod/compose.yaml` et `deploy/prod/agent.hcl` : installés par `stack-sync` à chaque release. Une modification passe par une PR, puis un tag.
- `deploy/staging/compose.yaml` et `deploy/staging/agent.hcl` : installés par `stack-sync` (mode commit) à chaque commit de `dev`, s'il est signé par le bot de review (`review-bot@calixteair.fr`) ou par Calixteair. Un merge par le bouton de GitHub n'est jamais déployé.

### 3.2 Réinitialisation des données

MySQL n'exécute `/docker-entrypoint-initdb.d` que si le volume est vide. Pour qu'un volume déjà créé suive le schéma et l'import, l'image `db` rejoue ces scripts au démarrage quand ils ont changé (`database/bin/schema-sync.sh`) :
- empreinte (sha256 des noms et contenus des `*.sql`) comparée à celle de la table `_schema_sync` ; identique → rien à faire ;
- différente → tous les scripts rejoués dans l'ordre, puis empreinte enregistrée ;
- le healthcheck (`db-healthcheck`) n'est vert qu'après cette synchro : l'app attend, et un script en erreur laisse la base `unhealthy`, donc `stack-sync` revient à la version précédente.

Pas de service one-shot : `stack-sync` exige que tous les conteneurs de la stack tournent. Pas d'Alembic : la base est entièrement dérivée du CSV, aucune donnée saisie n'est à migrer.

**Règle pour les scripts d'init** : ils doivent être rejouables sur une base qui contient déjà leurs tables (`DROP TABLE IF EXISTS` puis `CREATE`, insertion complète), et supprimer eux-mêmes une table renommée. Sur un volume neuf ils passent deux fois de suite (init de MySQL puis synchro), sans effet. Pendant la synchro d'un redéploiement, l'app peut voir brièvement des tables vides.

En dernier recours (volume incohérent) : `docker compose down -v && up -d`, sans risque, les données venant du CSV.

### 3.3 Gateway LLM

- Pas de conteneur Ollama sur le VPS : la gateway appelle l'Ollama du PC par le tailnet (`OLLAMA_URL=http://100.64.0.1:11434`, modèle `qwen2.5:7b`, version instruct : le même qu'OpenRouter, mieux adapté que la variante « coder » pour commenter des chiffres en français). PC éteint → OpenRouter en mode `auto`, 503 en mode `ollama`.
- Côté PC, Ollama n'écoute que sur `127.0.0.1` et est exposé au tailnet par `tailscale serve --tcp 11434`. Les ACL Headscale n'ouvrent au VPS que le port 11434 du PC.
- Clé OpenRouter : `secret/ai-jobs/<env>/llm`, champ `OPENROUTER_API_KEY`, rendue dans `.env` par bao-agent (policies `ai-jobs-<env>-read`, déjà sur `<env>/*`).
- Réseau `llm` partagé avec l'app seule : ni la base ni les conteneurs du réseau NPM ne joignent la gateway. La gateway ne relaie que les champs de génération courants et plafonne `max_tokens` (`LLM_MAX_TOKENS`, 1024 par défaut) : la clé ne peut servir ni à un autre modèle ni à des réponses sans limite.

### 3.4 Seconde prod Kubernetes (bonus)

Les manifests de `k8s/` tournent aussi sur le VPS, à côté de la prod Compose, sur un cluster **Kind** :
`https://ai-jobs-k8s.calixteair.fr`. Même idée que le cluster local du README, sans rien installer sur l'hôte
à part les binaires `kind` et `kubectl` : le nœud Kubernetes est un conteneur Docker, ses règles réseau
(kube-proxy, NetworkPolicy) restent dans ce conteneur, et Xray, NPM et les autres stacks ne changent pas.

```
Navigateur ─► Xray :443 ─► NPM ─(réseau nginx-reverse-proxy)─► ai-jobs-k8s-control-plane:30851 (NodePort)
                                                                └─► pods app ─► mysql, gateway ─► Ollama du PC (tailnet)
```

| | |
|---|---|
| Dossier | `projects/ai-jobs-k8s/` : copie de `k8s/` et `deploy/k8s/` |
| Déploiement | `deploy/k8s/deploy.sh vX.Y.Z` ou `sha-<commit>` (root, à la main) : crée le cluster s'il manque, `docker pull` puis `kind load` des images Harbor (aucun identifiant de registre dans le cluster), Secrets depuis `/run/ai-jobs/.env` (bao-agent de la prod), `kubectl apply -k`, puis Job d'import `mysql-import` supprimé, recréé et attendu (`Completed`, sinon échec du déploiement). Le Job a besoin de `ai-jobs-import` dans l'image `db` : versions construites après le merge de l’issue #51 seulement |
| Overlay | `deploy/k8s/kustomization.yaml` : sans les Secrets pédagogiques, PV `mysql-data-vps` à chemin fixe |
| Secrets | ceux de la prod Compose (`secret/ai-jobs/prod/*`) ; la base est une autre instance, avec les mêmes identifiants |
| Réseau du nœud | `ai-jobs-k8s` (`172.16.10.0/24`) créé par `deploy.sh` : les plages automatiques de Docker sont épuisées sur le VPS |
| Ports | aucun publié ; API Kubernetes sur `127.0.0.1` (port aléatoire, `kubectl --context kind-ai-jobs-k8s` en root) |
| NPM | proxy host `ai-jobs-k8s.calixteair.fr` → `http://ai-jobs-k8s-control-plane:30851`, Websockets ON, Let's Encrypt, Force SSL |
| Relance | `ai-jobs-k8s.service` (`/etc/systemd/system/`) : `docker start` du nœud après `vps-stacks.service`, arrêt avec 120 s de délai (MySQL s'éteint proprement) |
| Système | `/etc/sysctl.d/90-kind.conf` : `fs.inotify.max_user_instances = 512` (à 128, root était déjà à ~120) |

Sauvegarde : les données MySQL sont dans `projects/ai-jobs-k8s/data/mysql` (sous `/home`, sauvegardé ; copie des
fichiers à chaud, sans dump, acceptable car la base se reconstruit depuis le CSV). Le volume anonyme du nœud
(~540 Mo : etcd, kubelet) est dans `/var/lib/docker/volumes`, sauvegardé. Les images du nœud (~3 Go) sont dans
`/var/lib/ai-jobs-k8s/containerd`, hors sauvegarde : `deploy.sh` les recharge. Après une restauration :
`deploy.sh <version>` recrée le cluster et le PVC se relie aux mêmes fichiers (vérifié : une ligne survit à
`kind delete cluster` puis `deploy.sh`).

Limites assumées : le conteneur du nœud est `privileged` (exigence de Kind) ; un conteneur du réseau
`nginx-reverse-proxy` peut joindre les ports du nœud (API et kubelet exigent un certificat client) ;
`sessionAffinity: ClientIP` envoie tout le trafic de NPM sur un même pod, le second ne sert qu'en cas de panne.

## 4. Mise en place de la production (une fois, par Calixteair)

1. **DNS** : `ai-jobs.calixteair.fr` → IP du VPS.
2. **OpenBao** : `vps-soc-config/ai-jobs/setup-bao.sh` (secret `secret/ai-jobs/prod/mysql` généré, policy `ai-jobs-prod-read`, AppRole `ai-jobs-prod`, `/etc/bao/ai-jobs/role_id` et `secret_id`).
3. **VPS** : `ansible-playbook … --tags stack_sync` (politique `ai-jobs`, utilisateur `ci-ai-jobs`, clé de déploiement GitHub), puis ajouter la clé publique affichée comme *deploy key* (lecture seule) du dépôt.
4. **Jenkins** : clé privée de `ci-ai-jobs` dans OpenBao `secret/cicd/groupes/ai-jobs/deploy` (clé `ssh_key_b64`).
5. **NPM** : proxy host `ai-jobs.calixteair.fr` → `http://ai-jobs-app:8501`, **Websockets Support : ON** (sinon Streamlit reste bloqué sur « Please wait… »), SSL Let's Encrypt, Force SSL.
6. **Release** : `git tag -s vX.Y.Z -m "…" <commit de main>`, `git verify-tag vX.Y.Z`, `git push origin vX.Y.Z`.

## 5. Identifiants de la CI

Lus dans OpenBao par l'AppRole des projets de groupe (`secret/cicd/groupes/*` seulement) :

| Chemin | Contenu |
|---|---|
| `cicd/groupes/harbor/ai-jobs` | robot Harbor du projet `ai-jobs` (`username`, `token`) |
| `cicd/groupes/ai-jobs/staging-deploy` | clé privée de `ci-ai-jobs-staging` (`ssh_key_b64`) |
| `cicd/groupes/ai-jobs/staging-access` | compte de l'access list NPM du staging (`user`, `password`) |
| `cicd/groupes/ai-jobs/deploy` | clé privée de `ci-ai-jobs` (`ssh_key_b64`) |
| `cicd/groupes/ai-jobs/reviewer` | bot de review : clé OpenRouter (`openrouter_key`, plafonnée) et clé SSH de signature des merges (`ssh_key_b64`) |

Les builds de PR (dossier Jenkins `groupes-pr/`) n'ont accès à aucun de ces chemins.

## 6. Checklist de validation

- [ ] PR vers `dev` verte → review du bot → merge dans `dev`, commit signé par le bot
- [ ] Build de `dev` → images `:app-sha-<commit>` et `:db-sha-<commit>` sur Harbor
- [ ] `stack-sync ai-jobs-staging <commit>` (lancé par Jenkins, `<commit>` = merge du bot sur `dev`, voir §1 et §3.1) → staging redéployé → `/_stcore/health` 200
- [ ] Merge par le bouton de GitHub sur `dev` → `stack-sync` refuse (signature web-flow), le staging ne bouge pas
- [ ] Merge `dev` → `main` → images `:*-latest`, aucun déploiement
- [ ] Tag signé `vX.Y.Z` → prod déployée, `journalctl -t stack-sync` trace le déploiement
- [ ] Tag non signé → `stack-sync` refuse, la prod ne bouge pas
- [ ] `ssh` avec la clé staging ne peut pas déployer la prod (stack déduite du user)
- [ ] Aucun port MySQL exposé : `ss -tlnp | grep 3306` vide côté hôte
