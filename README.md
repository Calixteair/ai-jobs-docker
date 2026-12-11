# AI Jobs Market 2025–2026 — Projet Docker 4A

[![CI dev](https://img.shields.io/github/checks-status/Calixteair/ai-jobs-docker/dev?label=CI%20dev&logo=jenkins&logoColor=white)](https://jenkins.calixteair.fr/job/groupes/job/Calixteair/job/ai-jobs-docker/job/dev/)
[![Staging](https://img.shields.io/github/checks-status/Calixteair/ai-jobs-docker/dev?label=staging&logo=docker&logoColor=white)](https://ai-jobs-staging.calixteair.fr)
[![Prod Compose](https://img.shields.io/website?url=https%3A%2F%2Fai-jobs.calixteair.fr%2F_stcore%2Fhealth&label=prod%20compose&logo=docker&logoColor=white&up_message=en%20ligne&down_message=hors%20ligne)](https://ai-jobs.calixteair.fr)
[![Prod Kubernetes](https://img.shields.io/website?url=https%3A%2F%2Fai-jobs-k8s.calixteair.fr%2F_stcore%2Fhealth&label=prod%20k8s&logo=kubernetes&logoColor=white&up_message=en%20ligne&down_message=hors%20ligne)](https://ai-jobs-k8s.calixteair.fr)
[![Version prod](https://img.shields.io/github/v/tag/Calixteair/ai-jobs-docker?label=version%20prod&sort=semver)](https://github.com/Calixteair/ai-jobs-docker/tags)

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-dashboard-FF4B4B?logo=streamlit&logoColor=white)
![MySQL 8.4](https://img.shields.io/badge/MySQL-8.4%20LTS-4479A1?logo=mysql&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker%20Compose-v2-2496ED?logo=docker&logoColor=white)
![Kind](https://img.shields.io/badge/Kubernetes-Kind-326CE5?logo=kubernetes&logoColor=white)

Application Web d'analyse du marché de l'emploi IA (1 500 offres, 25 colonnes) : un dashboard
**Streamlit** qui lit une base **MySQL**, les deux dans des conteneurs distincts orchestrés par
**Docker Compose**. Une IA facultative est intégrée au dashboard (explication des graphiques, points clés,
filtre en langage naturel, questions libres) ; elle passe par une **gateway LLM** : Ollama, avec OpenRouter
en secours, au choix de l'utilisateur.

| Pastille | Ce qu'elle indique |
|---|---|
| **CI dev** | Dernier build Jenkins de `dev` : lint, tests unitaires et d'intégration, smoke tests, scan de secrets, images |
| **staging** | Même build : il ne passe au vert qu'après le déploiement du staging et son contrôle de santé |
| **prod compose** / **prod k8s** | Réponse de `/_stcore/health` sur l'URL publique (rafraîchie toutes les quelques minutes) |
| **version prod** | Dernier tag signé, c'est-à-dire la version déployée sur la prod Compose |

---

## Sommaire

1. [Démarrage rapide](#1-démarrage-rapide)
2. [Arrêter, réinitialiser, reconstruire](#2-arrêter-réinitialiser-reconstruire)
3. [Architecture](#3-architecture)
4. [Configuration (`.env`)](#4-configuration-env)
5. [IA dans le dashboard (gateway LLM)](#5-ia-dans-le-dashboard-gateway-llm)
6. [Tests](#6-tests)
7. [Environnements en ligne](#7-environnements-en-ligne)
8. [Kubernetes (bonus)](#8-kubernetes-bonus)
9. [Organisation du dépôt](#9-organisation-du-dépôt)
10. [Dépannage](#10-dépannage)
11. [Nouveautés](#11-nouveautés)
12. [Contribuer](#12-contribuer)

---

## 1. Démarrage rapide

**Prérequis** : Docker Engine 24+ (ou Docker Desktop) avec Docker Compose v2, Git, et une connexion Internet
au premier build (images de base, paquets Python). Rien d'autre : ni Python ni MySQL à installer sur la machine.

```bash
git clone https://github.com/Calixteair/ai-jobs-docker.git
cd ai-jobs-docker
cp .env.example .env          # valeurs par défaut prêtes à l'emploi, aucune à modifier
docker compose up --build
```

Depuis le ZIP du rendu, remplacer les deux premières lignes par la décompression de l'archive puis `cd` dans le
dossier obtenu.

Ouvrir **http://localhost:8501**.

> **Tout tourne sur votre machine.** Les trois images sont construites en local, la base est importée depuis le CSV
> du dépôt et l'IA utilise le conteneur `ollama` local. Aucun serveur de l'équipe n'est contacté : seuls Docker Hub,
> PyPI et le registre de modèles Ollama le sont au premier build, et OpenRouter uniquement si vous mettez une clé
> dans `.env`. Les environnements en ligne ([§7](#7-environnements-en-ligne)) sont à part et facultatifs.

La commande reste au premier plan et affiche les logs : `Ctrl+C` arrête la stack (données conservées).
Pour la lancer en arrière-plan : `docker compose up --build -d`.

Au premier lancement, Compose construit trois images (application, base, gateway), crée la base et
y importe les 1 500 offres. L'application attend que la base soit prête (healthcheck) avant de démarrer.

> **Assistant IA et premier démarrage** : `.env.example` active le profil `ia`, qui lance aussi un
> conteneur Ollama et télécharge un petit modèle. La première fois, compter **9 à 16 minutes**
> selon la connexion (image Ollama de 5 Go + modèle de 400 Mo), puis tout reste en cache.
> Pour un démarrage rapide sans IA, mettre `COMPOSE_PROFILES=` dans `.env` : le dashboard fonctionne
> normalement, seules les fonctions IA sont indisponibles.

Raccourcis équivalents (si `make` est installé) : `make up` (démarre en arrière-plan et attend que tout soit sain),
`make ps`, `make logs`, `make down`. `make help` liste toutes les commandes.

**Ce que montre le dashboard** (une seule page, chiffres lus dans MySQL à chaque affichage) :

- **Présentation** du projet et du dataset (offres, métiers, pays, compétences, période), état de la connexion à la base ;
- **6 filtres** dans la barre latérale (pays, niveau d'expérience, secteur, mode de travail, catégorie de métier, métier) et un bouton de réinitialisation ;
- **4 indicateurs** : nombre d'offres, salaire moyen, salaire médian, niveau de demande ;
- **5 graphiques** : salaire par métier, salaire par pays, compétences les plus demandées, répartition du télétravail,
  salaire par niveau d'expérience ; chacun avec son tableau de données ;
- **2 analyses originales** avec leur interprétation et leurs limites : les rôles LLM sont-ils mieux payés,
  et quelles compétences vont avec les salaires les plus hauts ;
- **des fonctions IA** (facultatives), chacune sur un bouton : filtre en langage naturel, « Ce qu'il faut retenir »
  sur les indicateurs, comparaison au marché entier, « Expliquer ce graphique » sous chaque graphique, et une zone
  de questions libres en bas de page. L'utilisateur choisit le modèle (Ollama ou OpenRouter) et voit toujours
  lequel a répondu ([§5](#5-ia-dans-le-dashboard-gateway-llm)).

Tout suit les filtres. Si la base ne répond plus, la page affiche un message clair et un bouton « Réessayer ».

## 2. Arrêter, réinitialiser, reconstruire

| Besoin | Commande | Données |
|---|---|---|
| Arrêter | `docker compose down` | **conservées** (volume `mysql_data`) |
| Redémarrer | `docker compose up -d` | retrouvées telles quelles |
| Repartir d'une base vide | `docker compose down -v` puis `docker compose up --build` | supprimées puis réimportées depuis le CSV |
| Tout reconstruire depuis zéro | voir ci-dessous | supprimées puis réimportées |

Reconstruction complète (test T8 du sujet) : conteneurs, volumes et images supprimés, puis tout est
reconstruit sans cache.

```bash
docker compose down -v --rmi all
docker compose build --no-cache
docker compose up
```

Avec le profil `ia` actif (défaut de `.env.example`), `--rmi all` supprime aussi l'image `ollama/ollama` (5 Go) :
le `docker compose up` suivant la retélécharge (9 à 16 min). Pour une reconstruction rapide, mettre d'abord
`COMPOSE_PROFILES=` dans `.env`.

## 3. Architecture

```mermaid
flowchart LR
    user([Navigateur]) -->|"localhost:8501<br/>seul port publié"| app

    subgraph compose["Docker Compose — réseau interne backend"]
        app["app<br/>Streamlit<br/>image construite (Dockerfile)"]
        db[("db<br/>MySQL 8.4<br/>image construite (database/Dockerfile)")]
        gw["gateway<br/>FastAPI<br/>image construite (gateway/Dockerfile)"]
        ollama["ollama<br/>profil « ia »<br/>image officielle"]
        app -->|"db:3306<br/>nom de service, jamais d'IP"| db
        app -->|"gateway:8000"| gw
        gw -->|"ollama:11434"| ollama
    end

    db --- vol[("volume mysql_data")]
    ollama --- volm[("volume ollama_models")]
    gw -.->|"secours HTTPS<br/>si une clé est fournie"| or["OpenRouter"]
```

| Service | Rôle | Image | Port publié |
|---|---|---|---|
| `app` | Dashboard Streamlit : lit la base, affiche KPI, filtres, graphiques et fonctions IA | construite : `python:3.12-slim` + code de `app/` | **8501** |
| `db` | MySQL 8.4 avec le schéma et les données importées | construite : `mysql:8.4` + CSV nettoyé + scripts d'initialisation | aucun |
| `gateway` | Point d'entrée unique vers les modèles de langage (Ollama, OpenRouter), limite le coût d'OpenRouter | construite : `python:3.12-slim` + `gateway/` | aucun |
| `ollama` | Petit modèle local (profil `ia`, facultatif) | `ollama/ollama:0.40.11` | aucun |

Points clés :
- **Le CSV n'est pas lu par le dashboard.** Il est nettoyé au build de l'image `db`
  (`pipeline/cleaning.py`), puis importé dans MySQL au premier démarrage. L'application ne lit que la base.
- **Persistance** : les données MySQL vivent dans le volume nommé `mysql_data`, qui survit à `docker compose down`.
- **Ordre de démarrage** : `app` ne démarre qu'une fois `db` saine (`depends_on: condition: service_healthy`).
  Le healthcheck de la base ne passe au vert qu'après l'import.
- **Redémarrage** : `restart: unless-stopped` sur tous les services (relancés après un plantage, pas après un arrêt volontaire).
- **Sécurité** : application et gateway tournent sans root (uid 10001), MySQL sous l'utilisateur `mysql` ; aucun secret dans le dépôt.

## 4. Configuration (`.env`)

Tous les paramètres sont dans `.env`, créé à partir de [`.env.example`](.env.example) (valeurs factices,
suffisantes en local). Le fichier `.env` n'est jamais commité.

| Variable | Défaut | Rôle |
|---|---|---|
| `MYSQL_DATABASE` | `ai_jobs` | Nom de la base |
| `MYSQL_USER` / `MYSQL_PASSWORD` | `ai_jobs_app` / `change-me` | Compte utilisé par l'application |
| `MYSQL_ROOT_PASSWORD` | `change-me-root` | Mot de passe root de MySQL |
| `DB_HOST` / `DB_PORT` | `db` / `3306` | Adresse de la base vue par l'application (nom du service Compose) |
| `APP_PORT` | `8501` | Port de la machine hôte vers Streamlit |
| `COMPOSE_PROFILES` | `ia` | `ia` démarre Ollama ; vide = pas d'IA locale |
| `AI_ENABLED` | `true` | `false` désactive l'assistant du dashboard : aucune requête à la gateway |
| `LLM_MODE` | `auto` | Mode proposé par défaut dans le dashboard : `auto`, `ollama` ou `openrouter` |
| `OLLAMA_URL` / `OLLAMA_MODEL` | `http://ollama:11434` / `qwen2.5:0.5b` | Modèle local utilisé par la gateway |
| `OPENROUTER_API_KEY` | vide | Facultatif : active le secours OpenRouter |
| `OPENROUTER_MODEL` | `qwen/qwen-2.5-72b-instruct` | Modèle utilisé sur OpenRouter |
| `OPENROUTER_RPM` | `10` | Requêtes OpenRouter acceptées par minute par la gateway, tous utilisateurs confondus (`0` = illimité) |

Une variable de base absente arrête Compose avec un message explicite (`Variable manquante, voir .env.example`).

## 5. IA dans le dashboard (gateway LLM)

L'IA est **facultative** : sans elle, le dashboard fonctionne à l'identique. Rien n'est généré à l'affichage de la
page, uniquement sur un clic, et chaque réponse porte la mention « générée par un modèle de langage, peut contenir
des erreurs ».

### Ce que l'utilisateur peut faire

| Où | Fonction | Ce que le modèle reçoit |
|---|---|---|
| Barre latérale | **Filtrer en langage naturel** (« postes seniors en France en télétravail ») | La demande (200 caractères au plus) et les valeurs possibles de chaque filtre, lues dans la base |
| Sous les indicateurs clés | **Ce qu'il faut retenir** : trois puces | Les filtres actifs et les quatre indicateurs |
| Sous les indicateurs clés (si un filtre est actif) | **Comparer au marché entier** : une ou deux phrases | Les indicateurs de la sélection et ceux de toutes les offres |
| Sous chacun des 5 graphiques et des 2 analyses | **Expliquer ce graphique** : deux à quatre phrases | Les filtres actifs et le seul tableau de ce graphique |
| Zone « Assistant IA », en bas de page | **Résumer la sélection** et **poser une question** libre (500 caractères au plus) | Un extrait de tous les résultats de la page |

Les réponses s'écrivent au fil de l'eau et restent affichées tant que les filtres et le modèle choisi ne changent pas.

### Choisir le modèle, et savoir lequel a répondu

Dans la barre latérale, section « Assistant IA », l'utilisateur choisit le backend, valable pour toutes les
fonctions IA de la page :

| Choix | Comportement |
|---|---|
| **Ollama, secours OpenRouter** (défaut) | Ollama s'il répond, sinon OpenRouter |
| **Ollama seul** | Ollama uniquement ; s'il est indisponible, message clair et rien n'est envoyé ailleurs |
| **OpenRouter seul** | OpenRouter directement (nécessite `OPENROUTER_API_KEY`) |

- Sous le choix, l'**état des deux backends** en direct : disponible, indisponible ou non configuré, avec le modèle.
  Si le choix ne peut pas répondre, un message le dit avant même le clic (« Ollama indisponible : choisissez
  OpenRouter ou le mode avec secours »).
- **Sous chaque réponse**, d'où elle vient : « via Ollama (qwen2.5:7b) », « via OpenRouter (…) », ou
  « via OpenRouter — secours, Ollama indisponible ».
- Le défaut se règle avec `LLM_MODE` (`auto`, `ollama` ou `openrouter`).

| Environnement | Ollama | OpenRouter |
|---|---|---|
| Local (`compose.yaml`) | conteneur `ollama`, `qwen2.5:0.5b` (petit, sur CPU) | si une clé est mise dans `.env` |
| Staging, prod Compose, prod Kubernetes | `qwen2.5:7b`, sur la machine du responsable devops, jointe par un réseau privé | `qwen/qwen-2.5-72b-instruct`, clé rangée dans OpenBao |

Le petit modèle local rend la stack autonome mais se trompe souvent (chiffres, lecture des filtres) ; les réponses
fiables viennent du `qwen2.5:7b`, de la même famille que le modèle d'OpenRouter.

### Sécurité et limites

- Le modèle ne reçoit que des **résultats déjà calculés par MySQL** pour les filtres actifs, bornés en taille
  (3 500 caractères pour le résumé), jamais la base ni le CSV. **Aucun SQL n'est généré ni exécuté.**
- **Filtre en langage naturel** : le modèle renvoie un JSON `{"pays": [...], "experience": [...], …}` ; chaque valeur
  est comparée aux options lues dans la base (`queries.filter_options`), seules celles qui y figurent sont cochées,
  le reste est jeté. Réponse illisible ou rien de reconnu : « Je n'ai pas compris la demande ». Les filtres posés
  restent visibles et modifiables.
- Libellés et questions sont nettoyés et placés entre balises dans le prompt ; les réponses sont affichées
  échappées (ni lien, ni image, ni HTML interprétés). Les prompts système sont versionnés dans
  [`app/prompts/`](app/prompts/) (`assistant_systeme.txt`, `filtre_systeme.txt`).
- **Protection de la clé OpenRouter** (la production est publique) : la gateway accepte au plus `OPENROUTER_RPM`
  requêtes OpenRouter par minute (10 par défaut, `0` = illimité), secours compris. Au-delà, elle répond `429`
  sans appeler OpenRouter, et le dashboard affiche « Trop de requêtes envoyées à OpenRouter : réessayez dans une
  minute ou choisissez Ollama ». `max_tokens` est aussi plafonné (`LLM_MAX_TOKENS`, 1024).
- Temps mesurés en local sur CPU avec `qwen2.5:0.5b` : 3 à 10 s pour les explications, points clés, comparaison
  et filtre ; 17 à 41 s pour un résumé ; plus d'une minute pour la toute première réponse (chargement du modèle).
  Sur le VPS avec `qwen2.5:7b` : environ 20 s pour une question.
- **Désactivation** : `AI_ENABLED=false` dans `.env` (puis `docker compose up -d`) : aucune requête ne part et la
  zone affiche « Assistant IA désactivé ». Gateway absente, 503, 429 ou délai dépassé (`LLM_TIMEOUT`, 120 s) :
  message clair, le reste du dashboard n'est pas touché.

### Fonctionnement technique

L'application n'appelle jamais un modèle directement : elle passe par le service `gateway` (FastAPI, API
compatible OpenAI, `POST http://gateway:8000/v1/chat/completions`), avec le mode choisi dans le champ `model`
(`auto`, `ollama` ou `openrouter`).

- Le modèle réel est fixé côté gateway (`OLLAMA_MODEL`, `OPENROUTER_MODEL`), pas par l'application.
- `GET /v1/backends` donne l'état des deux backends et la limite OpenRouter ; les en-têtes `X-LLM-Backend` et
  `X-LLM-Model` disent qui a répondu, avec quel modèle.
- Seuls `messages`, `stream`, `temperature`, `top_p`, `max_tokens` et `stop` sont relayés : une clé OpenRouter
  ne peut pas servir à autre chose.
- Sans backend, la gateway reste saine et répond 503 : le dashboard n'en dépend pas pour démarrer.
- Côté application : le client est [`app/llm.py`](app/llm.py) (comme `db.py` pour MySQL), les contextes et le
  filtre en langage naturel sont dans [`app/assistant.py`](app/assistant.py). Variables lues par l'app :
  `LLM_GATEWAY_URL`, `AI_ENABLED`, `LLM_MODE`, `LLM_TIMEOUT`.

## 6. Tests

| Commande | Ce qui est testé |
|---|---|
| `make venv` | Crée l'environnement Python de développement (une fois) |
| `make lint` | Style du code (ruff) |
| `make test` | Tests unitaires (nettoyage, requêtes, graphiques, analyses, client IA, gateway et sa limite OpenRouter) et tests d'interface du dashboard, fonctions IA comprises, avec une gateway simulée (`streamlit.testing.AppTest`). Mesure aussi la **couverture du code** (`app/`, `gateway/`, `pipeline/`) : 97 % au rendu, échec sous 90 % |
| `make test-int` | Tests d'intégration contre un vrai MySQL : schéma, import, et chaque requête du dashboard comparée au même calcul fait en pandas |
| `make test-persistence` | **T7** : écrit une donnée, `down` / `up`, vérifie qu'elle est toujours là |
| `make smoke` | **T1 à T5** sur la stack complète construite depuis zéro, puis suppression ; vérifie aussi l'**IA indisponible** : sans Ollama ni clé OpenRouter, la gateway reste saine et répond 503 (modes `ollama` et `auto`), le dashboard répond toujours 200 |
| `make test-ia` | **IA de bout en bout** : gateway + Ollama (profil `ia`, `qwen2.5:0.5b`), une vraie génération en mode `ollama` (réponse 200, en-tête `X-LLM-Backend: ollama`), sans aucune clé. Aucun port publié ; le modèle reste dans le volume `<projet>_ollama_models` (cache), `IA_RESET=1` le supprime |
| `make test-rebuild` | **T8** : supprime conteneurs, volumes et images, reconstruit sans cache, vérifie les 1 500 offres et la réponse de l'application (~1 min 30) |

Correspondance avec les tests du sujet :

| Test | Vérification | Automatisé par | Preuve |
|---|---|---|---|
| T1 Construction | Les images se construisent | `make smoke` | [`T1_build.txt`](rapport/preuves/T1_build.txt) |
| T2 Démarrage | Tous les services démarrent | `make smoke` | [`T2_demarrage.txt`](rapport/preuves/T2_demarrage.txt) |
| T3 État | Les conteneurs sont `healthy` | `make smoke` | [`T3_etat.txt`](rapport/preuves/T3_etat.txt) |
| T4 Web | `/_stcore/health` et la page d'accueil répondent 200 | `make smoke` | [`T4_web.txt`](rapport/preuves/T4_web.txt), [`T4_dashboard.png`](rapport/preuves/T4_dashboard.png) |
| T5 Connexion | L'application joint la base par son nom de service et y lit les 1 500 offres, puis joint la gateway | `make smoke` | [`T5_connexion.txt`](rapport/preuves/T5_connexion.txt) |
| T6 Filtres | Les filtres changent les indicateurs, graphiques et analyses | `make test` (tests d'interface `AppTest`) | [`T6_filtres.txt`](rapport/preuves/T6_filtres.txt) (essai dans l'application réelle), [`T6_filtre_france.png`](rapport/preuves/T6_filtre_france.png) |
| T7 Persistance | Les données survivent à `down` / `up` | `make test-persistence` | [`T7_persistance.txt`](rapport/preuves/T7_persistance.txt) |
| T8 Reconstruction | Tout se reconstruit depuis zéro et les 1 500 offres sont réimportées | `make test-rebuild` (procédure du [§2](#2-arrêter-réinitialiser-reconstruire)) | [`T8_reconstruction.txt`](rapport/preuves/T8_reconstruction.txt) |

Les mêmes commandes tournent dans la CI Jenkins à chaque PR, sauf deux, trop longues ou dépendantes du réseau :
- `make test-rebuild` : reconstruire sans cache retélécharge tous les paquets ; il ne tourne que sur `dev`, `main`
  et les tags (les PR ont déjà T1 avec `make smoke`) ;
- `make test-ia` : ne tourne que sur `dev`, `main`, les PR qui modifient la gateway, `compose.yaml`,
  le `Makefile`, le `Jenkinsfile` ou `scripts/test_ia.sh`, et les builds lancés avec le paramètre `TEST_IA`.
  Durée mesurée dans Jenkins : 2 min 21 s au premier build (image et modèle à télécharger), 36 s ensuite (modèle en cache).
  En local : 22 s avec le modèle en cache, 35 s sans le modèle (~400 Mo), ~16 min au tout premier
  lancement (image `ollama/ollama` de 5 Go à télécharger).

Les preuves sont dans [`rapport/preuves/`](rapport/preuves/).

## 7. Environnements en ligne

Le projet est aussi déployé sur un VPS, derrière un reverse proxy HTTPS.

| Environnement | URL | Mis à jour par | Accès |
|---|---|---|---|
| **Staging** | https://ai-jobs-staging.calixteair.fr | chaque merge signé dans `dev` (automatique) | identifiant / mot de passe (un compte par membre et pour l'enseignant) |
| **Prod Compose** | https://ai-jobs.calixteair.fr | un tag `vX.Y.Z` signé par le responsable devops | public |
| **Prod Kubernetes** | https://ai-jobs-k8s.calixteair.fr | `deploy/k8s/deploy.sh vX.Y.Z` (manuel) | public |

```mermaid
flowchart LR
    pr["Pull request"] -->|"tests seulement"| ci{{"Jenkins"}}
    ci -->|"merge signé dans dev"| imgs["Images sur le registre<br/>:app-sha-commit…"]
    imgs --> staging["Staging"]
    dev["dev"] -->|"PR de release<br/>1 approbation"| main["main"]
    main -->|"tag vX.Y.Z signé"| prod["Prod Compose"]
    main -.->|"deploy.sh vX.Y.Z"| k8s["Prod Kubernetes"]
```

- Un merge par le bouton de GitHub n'est **pas** déployé : seuls les commits signés par le bot de revue
  ou par le responsable devops partent en staging, et seul un tag signé part en production.
- L'IA y utilise `qwen2.5:7b` (Ollama sur la machine du responsable devops, jointe par un réseau privé), avec
  OpenRouter en secours quand cette machine est éteinte ([§5](#5-ia-dans-le-dashboard-gateway-llm)).
- Les mots de passe de la base et la clé OpenRouter sont rangés dans un gestionnaire de secrets (OpenBao)
  sur le VPS ; ils ne sont ni dans le dépôt ni dans Jenkins.
- Détails : [`docs/VPS_SETUP.md`](docs/VPS_SETUP.md).

## 8. Kubernetes (bonus)

La même application tourne sur un cluster **Kind** (un nœud Kubernetes dans un conteneur Docker), avec les
manifests de [`k8s/`](k8s/).

**Prérequis** en plus de Docker : [`kind`](https://kind.sigs.k8s.io/docs/user/quick-start/#installation) et
[`kubectl`](https://kubernetes.io/docs/tasks/tools/).

```bash
make k8s-up       # crée le cluster, construit les images, les charge dans le nœud (kind load), applique k8s/
make k8s-status   # déploiements, Job, pods, services, PVC et règles réseau du namespace ai-jobs
# http://localhost:30851
make k8s-test     # Job d'import rejoué, pods app supprimés (résilience), pod MySQL supprimé (persistance)
make k8s-import   # relance seulement le Job d'import et affiche ses logs
make k8s-down     # supprime le cluster et ses données
```

| Compose | Kubernetes (`k8s/`) |
|---|---|
| `.env` | ConfigMap `ai-jobs-config` + Secrets `ai-jobs-db`, `ai-jobs-llm` (valeurs pédagogiques) |
| service `db`, volume `mysql_data` | Deployment `mysql` (stratégie `Recreate`), PVC `mysql-data`, Service `mysql` |
| service `app`, port 8501 | Deployment `app` (2 répliques, sondes sur `/_stcore/health`), Service NodePort 30851 |
| service `gateway`, réseau interne | Deployment `gateway`, Service `gateway`, NetworkPolicy : seule l'app joint la gateway ; la base n'accepte que l'app et le Job d'import |
| import au premier démarrage de `db` | Job `mysql-import` (`import-job.yaml`), même image et même logique d'import |
| healthcheck `db-healthcheck` | `startupProbe` et `readinessProbe` de MySQL |

- L'import réutilise l'image `db` : le CSV nettoyé et les scripts d'initialisation sont dans l'image,
  donc une base vide est remplie à son premier démarrage, comme avec Compose. Le Job `mysql-import` rejoue
  la même logique contre le Service `mysql` à chaque `make k8s-up` : sans effet sur une base complète
  (1 500 offres, aucun doublon), réimport d'une base vidée. Il finit en `Completed`.
- `make k8s-test` (`scripts/k8s-resilience.sh`) prouve la résilience (pods app supprimés, dashboard sans
  coupure), la persistance (pod MySQL supprimé, données retrouvées sur le PVC) et l'idempotence du Job ;
  sorties réelles dans [`rapport/preuves/K8s_*`](rapport/preuves/).
- Les pods tournent sans root, avec un système de fichiers en lecture seule, sans privilèges ni jeton d'API Kubernetes.
- Pas de pod Ollama dans le cluster local : l'assistant y est indisponible, ou passe par OpenRouter si une clé
  est mise dans le Secret `ai-jobs-llm`.
- Les mêmes manifests servent à la prod Kubernetes du VPS ([`docs/VPS_SETUP.md` §3.4](docs/VPS_SETUP.md#34-seconde-prod-kubernetes-bonus)).

## 9. Organisation du dépôt

```
.
├── app/                      # dashboard Streamlit : app.py (page), db.py (connexion), queries.py (SQL),
│                             #   charts.py (graphiques), analyses.py (interprétations), formatting.py,
│                             #   llm.py (appel à la gateway), assistant.py + prompts/ (assistant IA)
├── data/                     # dataset brut ai_jobs_market_2025_2026.csv
├── pipeline/                 # nettoyage du dataset (cleaning.py), exécuté au build de l'image db
├── database/
│   ├── Dockerfile            # image MySQL 8.4 + données nettoyées + scripts
│   ├── scripts_initialisation/   # schéma et import, exécutés au premier démarrage
│   ├── requetes/             # requêtes SQL du dashboard
│   └── bin/                  # entrypoint, healthcheck, resynchronisation du schéma
├── gateway/                  # gateway LLM (FastAPI) et son Dockerfile
├── Dockerfile                # image de l'application
├── compose.yaml              # orchestration locale (app, db, gateway, ollama)
├── .env.example              # modèle de configuration, sans secret
├── k8s/                      # bonus Kubernetes (Kind)
├── deploy/                   # déploiement sur le VPS (staging, prod, prod Kubernetes)
├── tests/                    # tests unitaires et d'intégration (pytest)
├── scripts/                  # smoke tests T1–T5, persistance T7, reconstruction T8, test IA de bout en bout
├── docs/                     # cadrage, roadmap, documentation data, mise en place du VPS
├── rapport/                  # rapport et preuves des tests
├── Makefile                  # commandes communes (local et CI)
└── Jenkinsfile               # pipeline CI/CD
```

## 10. Dépannage

| Symptôme | Cause probable | Solution |
|---|---|---|
| `port is already allocated` sur 8501 | Port déjà utilisé sur la machine | Changer `APP_PORT` dans `.env`, puis ouvrir `http://localhost:<APP_PORT>` |
| `Variable manquante, voir .env.example` | Fichier `.env` absent | `cp .env.example .env` |
| Premier démarrage très long | Téléchargement d'Ollama et du modèle (profil `ia`) | Attendre (9 à 16 min la première fois) ou mettre `COMPOSE_PROFILES=` dans `.env` |
| `app` ne démarre pas, `db` « unhealthy » | Import en échec | `docker compose logs db`, puis `docker compose down -v && docker compose up --build` |
| Page bloquée sur « Please wait… » derrière un proxy | WebSockets non relayés | Activer le support WebSocket du reverse proxy |
| `ReadTimeoutError … files.pythonhosted.org` pendant le build | Réseau lent ou filtré vers PyPI | Relancer `docker compose build` ; derrière un proxy, configurer le proxy de Docker |
| Fonctions IA « indisponibles » | Ollama pas encore prêt, ou profil `ia` désactivé | `docker compose ps ollama` ; le dashboard reste utilisable |
| « Ollama indisponible : choisissez OpenRouter… » | « Ollama seul » choisi alors qu'Ollama ne répond pas | Choisir « Ollama, secours OpenRouter » (avec une clé) ou attendre Ollama |
| « OpenRouter n'est pas configuré » | Aucune `OPENROUTER_API_KEY` | Mettre une clé dans `.env`, ou choisir Ollama |
| « Trop de requêtes envoyées à OpenRouter » | Limite `OPENROUTER_RPM` atteinte | Attendre une minute, choisir Ollama, ou relever `OPENROUTER_RPM` |

## 11. Nouveautés

| Version | Contenu |
|---|---|
| **v1.2.1** (rendu) | Correctifs : « Expliquer ce graphique » reçoit toutes les lignes tracées par le graphique ; fins de ligne LF forcées (un clone sous Windows cassait le conteneur de la base). Rapport PDF (`rapport/Rapport_Projet_Docker_4A.pdf`) et documentation détaillée : [`docs/CICD.md`](docs/CICD.md), [`docs/IA.md`](docs/IA.md), [`docs/KUBERNETES.md`](docs/KUBERNETES.md). |
| **v1.2.0** | **IA intégrée au dashboard** : filtre en langage naturel, « Ce qu'il faut retenir », comparaison au marché, « Expliquer ce graphique », questions libres ; choix du modèle (Ollama, secours OpenRouter) et origine de chaque réponse ; limite de coût OpenRouter. **Tests** : preuves T1 à T8, reconstruction T8 et test IA de bout en bout dans la CI. **Kubernetes** : Job d'import idempotent, tests de résilience et de persistance. README revu après un essai à blanc. |
| **v1.1.0** | Dashboard complet (filtres, indicateurs, 5 graphiques, 2 analyses, cache, gestion des erreurs), import de la base au démarrage et requêtes SQL, gateway LLM en production (`qwen2.5:7b`), seconde production Kubernetes. |
| **v1.0.0** | Socle Docker : Dockerfile de l'application, Compose complet (application + MySQL), CI Jenkins (tests, smoke T1 à T5, scans), déploiement signé du staging et de la production. |

Historique complet : [tags](https://github.com/Calixteair/ai-jobs-docker/tags) et [pull requests](https://github.com/Calixteair/ai-jobs-docker/pulls?q=is%3Apr+is%3Amerged).

## 12. Contribuer

Branches `feature/<issue>-<titre>` → PR vers `dev` (staging) → PR de release vers `main` (production).
Conventions, revue et CI : [`CONTRIBUTING.md`](CONTRIBUTING.md). Cadrage et planning :
[`docs/CADRAGE.md`](docs/CADRAGE.md), [`docs/ROADMAP.md`](docs/ROADMAP.md).

Projet réalisé en trinôme en 4e année à l'ESIEA (2026–2027) :
[@Calixteair](https://github.com/Calixteair), [@OutSar](https://github.com/OutSar), [@mhmargaux](https://github.com/mhmargaux).
