<!-- Page de garde -->

<div align="center">

**ESIEA — École d'ingénieurs du monde numérique**

Promotion 4A · Module de virtualisation et conteneurisation

<br><br>

# AI Jobs Market 2025–2026

## Projet Docker — rapport

Application conteneurisée d'analyse du marché de l'emploi en intelligence artificielle

<br><br>

**Membres du groupe**

Calixte Reymond — conteneurisation, CI/CD, IA, Kubernetes

Sarra Jerbi — données, base MySQL, requêtes

Margaux Henry — application Streamlit, dashboard

<br>

**Enseignant** : M. Zouhaier Touati

<br>

Année universitaire 2026–2027 · Décembre 2026

Dépôt : `github.com/Calixteair/ai-jobs-docker` · version rendue : v1.2.0

</div>

<div style="page-break-after: always;"></div>

## Sommaire

> Numéros de page à reporter lors de la conversion en PDF.

1. Introduction
2. Dataset
3. Architecture
4. Choix de la base
5. Préparation des données
6. Application Streamlit
7. Dockerfile
8. Docker Compose
9. Dashboard
10. Tests
    - Extensions (hors barème) : E1 CI/CD et environnements en ligne · E2 IA intégrée au dashboard · E3 Bonus Kubernetes
11. Difficultés
12. Conclusion
- Annexes

<div style="page-break-after: always;"></div>

## 1. Introduction

### 1.1 Contexte

Le marché des métiers de l'IA évolue vite : nouveaux rôles liés aux LLM, travail à distance, écarts de salaire entre pays. Le projet consiste à transformer un jeu de données sur ce marché (1 500 offres, 25 colonnes) en une application Web d'analyse entièrement déployée avec Docker.

### 1.2 Problématique et objectifs

Comment livrer une application d'analyse faite de plusieurs services (une interface Streamlit, une base de données) pour qu'une personne qui ne dispose que de Docker, du dossier du projet et du README puisse la reconstruire et l'utiliser sans aide ? Nos objectifs :

- **comprendre et préparer les données**, en gardant une trace de chaque transformation ;
- **modéliser une base MySQL** adaptée au dashboard, alimentée automatiquement au démarrage ;
- **construire un dashboard** qui lit uniquement la base, jamais le CSV ;
- **conteneuriser et orchestrer** l'ensemble avec Docker Compose, puis **prouver** son fonctionnement par les tests T1 à T8.

### 1.3 Organisation de l'équipe

Le travail a été découpé en trois zones : données et base (@OutSar), application et dashboard (@mhmargaux), conteneurisation, intégration continue et déploiement (@Calixteair). Toute modification passe par une pull request vers la branche `dev`, testée automatiquement avant d'être fusionnée. Trois versions jalonnent le projet : v1.0.0 (socle Docker, CI, déploiement signé), v1.1.0 (dashboard complet, gateway LLM en production, seconde production Kubernetes) et v1.2.0, la version du rendu (IA intégrée au dashboard, preuves T1 à T8, test IA en CI, Job d'import Kubernetes).

### 1.4 Plan du rapport

Le rapport suit la trame imposée. Ce qui dépasse le sujet (déploiement en ligne avec intégration continue, IA intégrée au dashboard, bonus Kubernetes) est regroupé dans une partie **« Extensions » (E1 à E3), placée entre la section 10 (Tests) et la section 11 (Difficultés)**, pour ne pas casser la numérotation imposée.

---

## 2. Dataset

### 2.1 Source et dimensions

Le fichier fourni, `ai_jobs_market_2025_2026.csv`, compte **1 500 lignes et 25 colonnes** ; une ligne correspond à une offre d'emploi. Les offres sont publiées de janvier 2025 à mars 2026 (15 mois distincts). L'exploration a été faite par un script reproductible (`pipeline/explore_dataset.py`), dont la sortie est versionnée dans `docs/data/`.

### 2.2 Variables

Nous avons classé les colonnes selon leur rôle dans l'analyse :

| Rôle | Colonnes principales | Usage |
|---|---|---|
| Identifiant | `job_id` (`AIJOB0001` à `AIJOB1500`) | Clé primaire, comptage des offres |
| Dimensions | `job_title` (25 métiers), `job_category` (12), `experience_level` (4), `country` (14), `remote_work` (3), `industry` (12)… | Filtres et regroupements |
| Mesures | `annual_salary_usd`, fourchette `salary_min/max_usd`, `demand_score`, `ai_salary_premium_pct`… | Indicateurs et graphiques |
| Temps | `posting_year`, `posting_month` | Période de publication |
| Liste | `required_skills` (compétences séparées par `\|`) | Top des compétences |
| Dérivées | `is_senior`, `is_remote_friendly`, `is_llm_role`, `salary_tier` | Se déduisent d'autres colonnes |

*Tableau 1 — Rôle des variables du dataset.*

### 2.3 Qualité

Les contrôles automatiques donnent un fichier propre sur la forme : aucune valeur manquante (y compris déguisée, comme `n/a` ou `-`), aucun doublon d'identifiant ni d'offre, aucune valeur hors plage. Quatre colonnes ont un type à corriger : le salaire, écrit `239000.0`, est un entier ; les trois indicateurs `is_*` sont des booléens.

Les problèmes sont sur le fond :

- **Compétences répétées** dans 119 offres (`SQL` deux fois dans `AIJOB0004`, par exemple).
- **Salaires au-dessus de la fourchette** : 288 offres (19,2 %), jamais au-delà de 1,2 fois le maximum ; 127 offres sont exactement à ce plafond.
- **Années d'expérience incohérentes** : dans la tranche du niveau pour 26,7 % des offres seulement, environ 6 ans en moyenne à tous les niveaux.
- **Déséquilibre temporel** : 58,4 % des offres datent de janvier à mars 2026.
- **Offres sans pays** : 82 offres « Global », toutes avec la ville « Remote ».

### 2.4 Limites

Ces constats indiquent un jeu de données **pédagogique, vraisemblablement généré** : salaires plafonnés artificiellement, années d'expérience sans lien avec le niveau ni le salaire (corrélation de 0,08). Nos résultats décrivent donc ce jeu de données, pas le marché réel, et le dashboard l'affiche dès la page d'accueil.

> [À compléter par @OutSar]

---

## 3. Architecture

### 3.1 Vue d'ensemble

L'application est découpée en services indépendants, un par conteneur, reliés par un réseau Docker interne. Le sujet en impose deux (l'application et la base) ; nous en avons ajouté deux pour l'IA du dashboard, chacun justifié par une responsabilité distincte.

```mermaid
flowchart LR
    user([Navigateur]) -->|"localhost:8501<br/>seul port publié"| app

    subgraph compose["Docker Compose — réseau interne backend"]
        app["app<br/>Streamlit"]
        db[("db<br/>MySQL 8.4")]
        gw["gateway<br/>FastAPI"]
        ollama["ollama<br/>profil « ia »"]
        app -->|"db:3306<br/>nom de service"| db
        app -->|"gateway:8000"| gw
        gw -->|"ollama:11434"| ollama
    end

    db --- vol[("volume mysql_data")]
    ollama --- volm[("volume ollama_models")]
    gw -.->|"secours HTTPS<br/>si une clé est fournie"| or["OpenRouter"]
```

*Figure 1 — Architecture de la stack Docker Compose.*

| Conteneur | Rôle | Pourquoi un conteneur à part |
|---|---|---|
| `app` | Dashboard Streamlit | Exigé ; se remplace sans toucher aux données |
| `db` | MySQL 8.4, schéma et données importées | Exigé ; cycle de vie (données persistantes) différent de celui du code |
| `gateway` | Point d'entrée unique vers les modèles de langage | Isole la clé d'API et le choix du modèle |
| `ollama` | Petit modèle local, facultatif (profil `ia`) | Image lourde (environ 5 Go), activable sans changer le reste |

*Tableau 2 — Rôle de chaque conteneur.*

### 3.2 Flux

1. **À la construction** de l'image `db`, le CSV brut est nettoyé ; seuls les CSV nettoyés et les scripts SQL entrent dans l'image.
2. **Au premier démarrage de `db`**, MySQL crée les tables et importe les données ; son healthcheck ne passe au vert qu'après l'import.
3. **Ensuite**, `app` démarre et joint `db:3306` **par le nom du service**, jamais par une adresse IP. Le CSV n'est jamais lu par le dashboard.
4. **Sur un clic**, les fonctions IA passent par `gateway:8000`, qui choisit le modèle (Ollama ou OpenRouter).

Seul le port 8501 est publié sur l'hôte : la base et la gateway ne sont joignables que depuis le réseau interne.

---

## 4. Choix de la base

### 4.1 MySQL plutôt que MongoDB

Nous avons retenu **MySQL 8.4** (version LTS, support long), à partir de la forme des données et des requêtes du dashboard.

**Avantages dans ce projet :**

1. **Des données tabulaires au schéma fixe** : toutes les offres ont les mêmes colonnes, sans structure imbriquée (hormis les compétences). Les types stricts (`ENUM`, `DECIMAL`, contraintes `CHECK`) rejettent une donnée invalide dès l'import.
2. **Un dashboard fait d'agrégations filtrées** : indicateurs et graphiques sont des `GROUP BY` combinés à des `WHERE`, ce que SQL exprime le plus simplement.
3. **Des compétences en relation plusieurs-à-plusieurs** : une table de liaison avec clés étrangères garantit l'intégrité, et le top des compétences devient une jointure.

**Limites :**

1. La liste de compétences doit être **éclatée avant l'import**, là où MongoDB l'aurait stockée telle quelle.
2. MySQL n'a **pas de fonction `MEDIAN()`**, alors que le salaire médian est obligatoire : il faut des fonctions de fenêtre.
3. Le **schéma est rigide** : une nouvelle colonne impose de modifier la table.

Ici, les données sont homogènes, chargées une fois et seulement lues : MySQL est le choix le plus simple et le plus sûr.

### 4.2 Modèle

```mermaid
erDiagram
    jobs ||--|{ job_skills : "requiert"
    skills ||--|{ job_skills : "est requise par"
    jobs {
        CHAR(9) job_id PK
        VARCHAR(40) job_title
        ENUM experience_level
        INT annual_salary_usd
        VARCHAR(30) country
        ENUM remote_work
        TINYINT demand_score
        BOOLEAN is_llm_role
    }
    skills {
        SMALLINT skill_id PK
        VARCHAR(50) name UK
    }
    job_skills {
        CHAR(9) job_id PK
        SMALLINT skill_id PK
    }
```

*Figure 2 — Modèle logique de la base (extrait des colonnes de `jobs` ; schéma complet dans `docs/data/schema_base.md`).*

| Table | Lignes | Clé primaire | Clés étrangères |
|---|---|---|---|
| `jobs` | 1 500 | `job_id` | — |
| `skills` | 93 | `skill_id` (+ `name` unique) | — |
| `job_skills` | 9 428 | `(job_id, skill_id)` | vers `jobs` et `skills` |

*Tableau 3 — Tables de la base.*

Les types sont choisis d'après les valeurs réelles : `CHAR(9)` pour l'identifiant, `DECIMAL` pour les pourcentages, `ENUM` pour le niveau et le mode de travail (toute valeur inconnue est refusée). Les autres libellés (pays, secteur…) restent de simples colonnes : sans attribut propre, une table de référence n'apporterait qu'une jointure de plus. Les six colonnes filtrées sont indexées.

Cinq requêtes de référence (salaire par métier, par pays, par niveau, répartition du télétravail, top des compétences) ont été écrites et validées avant le code de l'application, dans `database/requetes/`. La médiane y est calculée par fonctions de fenêtre (`ROW_NUMBER()` et `COUNT(*) OVER`), avec la même définition que pandas ; elle est identique à pandas sur les 43 groupes testés.

> [À compléter par @OutSar]

---

## 5. Préparation

### 5.1 Nettoyage

Chaque décision part d'un constat chiffré de l'exploration et est appliquée par `pipeline/cleaning.py`, qui produit un journal de nettoyage. Les principales :

| Constat | Décision | Raison |
|---|---|---|
| `/` présent dans `CI/CD` | Découper uniquement sur `\|` | Sinon ces compétences seraient cassées |
| 119 offres avec une compétence répétée | Dédoublonner | Sinon `SQL` serait compté 452 fois pour 422 offres |
| Libellés proches (`Cloud` / `Cloud (AWS/GCP/Azure)`) | Ne pas fusionner | Demandés ensemble dans 9 offres ; fusionner serait subjectif |
| 288 salaires au-dessus de la fourchette | Conserver, ajouter `salary_above_range` | Les supprimer retirerait près d'un salaire Lead sur deux |
| Années d'expérience sans lien avec le niveau | Utiliser `experience_level` seul | Les années se comportent comme une valeur aléatoire |
| 58,4 % des offres en 2026 | Conserver, ajouter `posting_period` | Biais d'échantillonnage : aucune comparaison en volume |

*Tableau 4 — Décisions de nettoyage.*

Le script vérifie aussi des invariants (colonnes dérivées cohérentes, pas de variante d'écriture d'une même compétence) et **arrête le nettoyage** si l'un d'eux est violé : si une nouvelle version du CSV contenait une anomalie, mieux vaut échouer que choisir arbitrairement.

### 5.2 Contrôles avant / après

| Contrôle | Avant | Après |
|---|---|---|
| Salaire annuel (1 500 lignes) | `239000.0` (décimal) | `239000` (entier) |
| Compétences de `AIJOB0004` | `…\|SQL\|Python\|Statistics\|SQL\|…` (10 mentions) | 9 compétences distinctes |
| Couples offre–compétence | 9 548 mentions | 9 428 liaisons |
| Colonnes de `jobs` | 25 (dont `required_skills`) | 27 (sans `required_skills`, avec `experience_rank`, `posting_period`, `salary_above_range`) |

*Tableau 5 — Quelques contrôles avant et après nettoyage (journal de nettoyage).*

### 5.3 Stratégie d'import

L'import est entièrement automatique : `cleaning.py` produit trois CSV (`jobs`, `skills`, `job_skills`), puis `01_schema.sql` crée les tables et `02_import.sql` les charge (`LOAD DATA INFILE`).

- Le nettoyage tourne **dans l'image de la base**, à sa construction : l'image est autonome, la même sert en local, en CI, en ligne et sous Kubernetes.
- Le **mode strict de MySQL 8** arrête l'import à la moindre valeur invalide : la base reste « unhealthy » et l'application ne démarre pas sur des données fausses. Résultat vérifié : 1 500 offres, 93 compétences, 9 428 liaisons, 0 avertissement.
- Les scripts sont **rejouables** (ils vident les tables avant de les remplir), ce qui permet de les réappliquer sur une base existante (section 8.3).

> [À compléter par @OutSar]

---

## 6. Application Streamlit

### 6.1 Organisation du code

L'application tient dans le dossier `app/`. Chaque module a une seule responsabilité, et un seul (`app.py`) connaît Streamlit :

| Module | Rôle |
|---|---|
| `app.py` | Interface : page, barre latérale, cache, messages d'erreur ; aucun SQL |
| `db.py` | Connexion à MySQL : configuration, moteur, attente de la base |
| `queries.py` | Requêtes SQL, chacune une fonction `(connexion, filtres) → tableau` |
| `charts.py` | Graphiques Plotly, sans accès à la base |
| `analyses.py` | Texte d'interprétation des deux analyses originales |
| `formatting.py` | Nombres écrits à la française (`194 892 $`, `+8,6 %`) |
| `llm.py`, `assistant.py` | Client de la gateway IA et contexte envoyé au modèle (extension E2) |

*Tableau 6 — Modules de l'application.*

Chaque partie se teste sans navigateur, et **les calculs sont faits par MySQL** (filtres, agrégations, médianes) : l'application n'envoie que des `SELECT` et ne lit jamais le CSV. pandas ne sert qu'à transporter un résultat jusqu'au graphique. Le trajet d'une donnée est toujours le même :

```
filtres choisis ──► app.py ──► cache ──► queries.py ──► MySQL (WHERE, GROUP BY)
                                                            │
        page ◄── charts.py (figure) / analyses.py (texte) ◄── tableau de résultats
```

Ce découpage garde chaque changement local : modifier une requête ne touche pas l'affichage, changer un graphique ne touche pas le SQL.

### 6.2 Connexion à la base

Les paramètres arrivent par variables d'environnement (`DB_HOST`, `DB_USER`…) remplies par Compose ; l'hôte par défaut est `db`, le nom du service. Le pilote, SQLAlchemy avec PyMySQL, est écrit en Python pur : rien à compiler dans l'image. Au démarrage, l'application réessaie la connexion (5 tentatives espacées de 2 s), et une connexion coupée est détectée avant usage (`pool_pre_ping`). Le mot de passe n'est jamais affiché ni journalisé.

### 6.3 Requêtes, filtres et cache

Les six filtres forment un objet unique, non modifiable ; chaque requête reçoit la même clause `WHERE`, construite par une seule fonction. Les filtres se combinent par `AND` (une offre doit les respecter tous), les valeurs d'un même filtre par `IN` (l'une ou l'autre). Les valeurs choisies passent en **paramètres liés**, jamais collées dans le texte SQL : seuls des noms de colonnes d'une liste fermée, écrite dans le code, entrent dans la requête, et aucune injection n'est possible. Les listes proposées dans les filtres sont lues dans la base.

MySQL n'a pas de fonction `MEDIAN()` : la médiane est calculée par **fonctions de fenêtre**. `ROW_NUMBER()` classe les salaires, `COUNT(*) OVER ()` les compte, et on garde le ou les rangs du milieu. Ces fonctions s'appliquent après le `WHERE` : la médiane suit donc les filtres.

Streamlit réexécute tout le script à chaque clic. Pour ne pas réinterroger la base à chaque fois, chaque résultat est gardé en cache 10 minutes (500 résultats au plus). La clé est le nom de la requête et les filtres, aux valeurs triées : deux sélections identiques donnent le même résultat, quel que soit l'ordre des clics. Les données ne changent qu'à un réimport, et dix minutes bornent le temps pendant lequel un ancien résultat peut rester affiché ; après une panne, cache et connexion sont vidés. Mesuré dans les journaux du test T6 (`T6_filtres.txt`) : le premier affichage envoie 11 requêtes de 2 à 18 ms, un changement de filtre en envoie 9, et un retour sur une sélection déjà vue n'en envoie aucune.

### 6.4 Gestion des erreurs

L'utilisateur ne voit jamais de trace d'erreur brute. Chaque situation a son message :

- **Variable d'environnement manquante** : « Configuration incomplète », avec le nom de la variable.
- **Base injoignable au démarrage**, après les 5 tentatives : « Base de données injoignable », les commandes à lancer (`docker compose ps`, `docker compose logs db`) et un bouton « Réessayer ».
- **Base arrêtée pendant l'utilisation** : le même message. Un `SELECT 1` à chaque affichage le détecte ; sans lui, la page afficherait encore « Base connectée » et d'anciens résultats venus du cache.
- **Tables absentes ou requête en échec** : « Lecture des données impossible », avec le même bouton.
- **Aucune offre pour les filtres choisis** : un avertissement ; les indicateurs affichent « — » plutôt qu'un zéro trompeur, et les graphiques ne sont pas tracés.

L'état de la connexion est visible en permanence en haut de la barre latérale : « Base connectée — MySQL 8.4.13 » ou « Base non connectée », jamais les deux. Essai réel : `docker compose stop db` fait apparaître le message, puis `docker compose start db` et « Réessayer » rendent la page.

![Figure 3 — Base arrêtée (`docker compose stop db`) : message clair et bouton « Réessayer », sans trace d'erreur](preuves/fig_base_injoignable.png)

Les journaux sortent sur la sortie standard (`docker compose logs app`) : la connexion, une ligne par requête réellement envoyée à MySQL avec sa durée, et une ligne par page affichée avec les filtres actifs.

---

## 7. Dockerfile

Le projet construit trois images. Celle de l'application est détaillée ici ; les deux autres suivent les mêmes principes.

### 7.1 Image de l'application

**Image de base : `python:3.12-slim`.** L'image officielle Python sur une Debian minimale, plus légère que l'image complète. Nous l'avons préférée à Alpine : pandas et `cryptography` fournissent des paquets précompilés pour Debian (glibc), pas pour Alpine (musl), où il aurait fallu tout compiler.

**Variables d'environnement.** Pas de cache pip ni de fichiers `.pyc` dans l'image, journaux affichés immédiatement dans `docker logs`.

**Ordre des couches.** `WORKDIR /app`, puis `requirements.txt` est copié et installé **avant** le code. Docker réutilise une couche tant que ce qu'elle copie ne change pas : modifier le code ne réinstalle pas les dépendances, et le build prend quelques secondes au lieu de plusieurs minutes.

**Utilisateur sans privilèges.** Le conteneur tourne sous un utilisateur `app` (uid 10001) : un processus compromis ne serait pas root.

**Fichiers copiés.** Seul le dossier `app/` entre dans l'image. Le `.dockerignore` exclut du contexte de build le `.env`, l'historique Git, l'environnement virtuel, les tests et la documentation : aucun secret local ne peut finir dans une image.

**Port et santé.** `EXPOSE 8501` documente le port (la publication se fait dans Compose). Le `HEALTHCHECK` interroge `/_stcore/health`, le point de santé natif de Streamlit, avec Python déjà présent (pas besoin d'ajouter `curl`) : Docker sait si l'application répond vraiment, pas seulement si le processus existe.

**Commande.** `CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", …]` en forme tableau : Streamlit reçoit directement le signal d'arrêt et s'arrête proprement. Sur `127.0.0.1`, il serait injoignable depuis l'extérieur du conteneur.

L'image pèse 674 Mo, surtout à cause de pandas, Plotly et Streamlit (Dockerfile complet en annexe A.2).

### 7.2 Image de la base

L'image de la base part de `mysql:8.4`, épinglée. Elle est construite **en deux étapes** : une image Python nettoie le CSV, puis l'image MySQL ne récupère que le résultat, sans Python ni pandas. Données et scripts sont dans l'image plutôt que montés depuis le dépôt : c'est l'image elle-même qui est déployée en ligne. Nous l'avons **durcie** : Trivy signalait des failles critiques dans deux outils inutiles (MySQL Shell et `gosu`), supprimés ; le conteneur tourne sous l'utilisateur `mysql`. Son healthcheck ne passe au vert qu'après l'import.

### 7.3 Image de la gateway

Même principe que l'application (`python:3.12-slim`, dépendances d'abord, utilisateur non root, healthcheck sur `/health`), pour une image de 137 Mo.

---

## 8. Docker Compose

`compose.yaml` décrit toute la stack : `cp .env.example .env` puis `docker compose up --build` suffisent. Le tableau suivant répond aux questions du sujet.

| Élément | Choix | Justification |
|---|---|---|
| **Services** | `app`, `db`, `gateway`, `ollama` en option | Un service par responsabilité |
| **Build / image** | `app`, `db`, `gateway` construits ; `ollama/ollama:0.40.11` (image officielle, épinglée) | Les trois premiers contiennent notre code ou nos données |
| **Ports** | Seul `8501`, réglable par `APP_PORT` | Base et gateway inaccessibles de l'extérieur, pas de conflit avec un MySQL local |
| **Réseau** | `backend` ; les services se joignent par leur nom | Les IP changent à chaque recréation, les noms jamais |
| **Volumes** | `mysql_data` ; `ollama_models` | Les données survivent à `down` (T7) ; le modèle n'est téléchargé qu'une fois |
| **Variables** | `.env`, modèle `.env.example` sans secret ; `${VAR:?message}` pour les obligatoires | Une variable oubliée arrête Compose avec un message clair |
| **Dépendances** | `depends_on: db: condition: service_healthy` | `depends_on` seul n'attend que le démarrage du conteneur, pas la fin de l'import |
| **Redémarrage** | `restart: unless-stopped` | Relance après un plantage, pas après un arrêt volontaire |
| **Ressources** | `ollama` : 2 CPU, 2 Go de RAM | Le modèle ne doit pas saturer la machine du correcteur |

*Tableau 7 — Choix de Docker Compose.*

### 8.1 Ordre de démarrage et état

La preuve T3 montre l'effet du healthcheck : `app` démarre 16 s après `db`, le temps de l'import.

```
NAME                IMAGE                    SERVICE   STATUS                    PORTS
ai-jobs-app-1       ai-jobs-app:preuve       app       Up 8 seconds (healthy)    0.0.0.0:8501->8501/tcp
ai-jobs-db-1        ai-jobs-db:preuve        db        Up 24 seconds (healthy)   3306/tcp, 33060/tcp
ai-jobs-gateway-1   ai-jobs-gateway:preuve   gateway   Up 24 seconds (healthy)   8000/tcp
```

*Figure 4 — `docker compose ps` : trois services sains, seul `app` publie un port (extrait de `rapport/preuves/T3_etat.txt`).*

### 8.2 L'IA reste facultative

`app` ne dépend au démarrage ni de `gateway` ni de `ollama`. Le conteneur `ollama` appartient au profil `ia` (activé dans `.env`) et ne télécharge son modèle (environ 400 Mo) qu'une fois. Sans lui, le dashboard fonctionne à l'identique.

### 8.3 Rejouer le schéma sur une base existante

MySQL n'exécute ses scripts d'initialisation que sur un volume **vide** : en ligne, une nouvelle version du schéma ne serait jamais appliquée. L'image `db` calcule une empreinte de ses scripts et données et les rejoue quand elle change (`schema-sync.sh`). Pas d'outil de migration : la base est entièrement dérivée du CSV.

---

## 9. Dashboard

### 9.1 Structure de la page

Le dashboard est une seule page, lue de haut en bas : présentation du projet et du dataset (chiffres lus dans la base), indicateurs clés, cinq visualisations, deux analyses originales. La barre latérale porte l'état de la connexion, les filtres et le bouton de réinitialisation.

![Figure 5 — Dashboard sans filtre : présentation, état de la connexion, indicateurs clés](preuves/T4_dashboard.png)

### 9.2 Indicateurs et filtres

| Indicateur | Calcul (MySQL, sur les offres filtrées) | Sans filtre |
|---|---|---|
| Offres | `COUNT(*)` | 1 500 |
| Salaire annuel moyen | `AVG(annual_salary_usd)` | 194 892 $ |
| Salaire annuel médian | Fonctions de fenêtre | 180 000 $ |
| Score de demande moyen | `AVG(demand_score)` | 87,5 / 100 |

*Tableau 8 — Indicateurs clés.*

La moyenne dépasse la médiane de 14 892 $ : quelques salaires élevés la tirent vers le haut, d'où l'intérêt d'afficher les deux. Les six filtres couvrent les cinq filtres imposés : pays (14 valeurs, « Global » compris), niveau d'expérience (4), secteur (12), mode de travail (3), catégorie de métier (12) et métier (25), sur six colonnes indexées dans la base (section 4). Un filtre vide ne restreint rien, plusieurs valeurs d'un même filtre s'ajoutent, et les filtres se combinent entre eux. Toute la page suit les filtres, y compris le texte d'interprétation des analyses ; seule la présentation décrit toujours le dataset entier.

![Figure 6 — Dashboard filtré sur Pays = France : 66 offres, indicateurs et graphiques recalculés](preuves/T6_filtre_france.png)

### 9.3 Visualisations

Chaque graphique porte comme titre la question à laquelle il répond.

| # | Question | Lecture, sans filtre |
|---|---|---|
| 1 | Quels métiers paient le plus ? | AI Solutions Architect en tête (251 577 $) |
| 2 | Où les salaires sont-ils les plus élevés ? | USA (226 190 $, 515 offres) en tête |
| 3 | Sur site, hybride ou à distance ? | Hybrid 45,7 %, Fully Remote 29,7 %, On-site 24,6 % |
| 4 | Quelles compétences sont les plus demandées ? | Python dans 62,8 % des offres, puis SQL (28,1 %) |
| 5 | Combien l'expérience rapporte-t-elle ? | De 150 039 $ (Entry) à 240 055 $ (Lead), +60 % |

*Tableau 9 — Les cinq visualisations.*

Choix de présentation :

- **Barres horizontales** pour les classements : les libellés longs (métiers, compétences) se lisent sans être penchés ni coupés.
- **Une barre de 100 % plutôt qu'un camembert** pour les modes de travail : trois parts se comparent mieux sur une même ligne que par des angles.
- **Moyenne et médiane côte à côte** par niveau d'expérience : leur écart montre si quelques salaires élevés tirent la moyenne.
- **Couleurs** : palette lisible par les daltoniens, déclinée pour le thème clair et le thème sombre. Une couleur suit ce qu'elle désigne : un mode de travail garde la sienne quand un filtre en retire un autre.
- **Rien n'est lisible seulement au survol** : l'infobulle donne le détail (médiane, minimum, maximum, nombre d'offres), et un tableau repliable « Voir les données » donne les mêmes valeurs sous chaque graphique. Un seul axe de valeurs par graphique, et pas de zoom, qui n'apporte rien sur des barres.

### 9.4 Analyses originales

Deux questions que les cinq graphiques ne tranchent pas. Chaque analyse présente un graphique, puis quatre blocs séparés : **Données**, **Traitement**, **Interprétation** (encadrée) et **À lire avec prudence**. Le lecteur sait ainsi toujours si une phrase vient des données, d'un calcul ou d'une conclusion. Le texte d'interprétation n'est pas écrit à l'avance : il est construit à partir du résultat de la requête, suit les filtres, et dit quand une comparaison n'est plus possible.

**Analyse 1 — Les rôles LLM sont-ils mieux payés que les autres ?**

- *Données* : la colonne `is_llm_role` marque cinq métiers (LLM Engineer, Generative AI Engineer, Prompt Engineer, AI Agent Developer, RAG Engineer), soit 327 offres sur 1 500.
- *Traitement* : salaire moyen et prime IA moyenne par type de rôle, puis par niveau d'expérience ; écart = (rôles LLM − autres rôles) / autres rôles.
- *Résultat* : 207 746 $ contre 191 309 $, soit **+8,6 %**. L'écart existe à chaque niveau mais varie beaucoup : +1,2 % (Entry), +9,3 % (Mid), +11,8 % (Senior), +9,9 % (Lead). La prime IA va dans l'autre sens : 9,0 % pour les rôles LLM contre 11,4 % pour les autres.
- *Interprétation* : dans ce dataset, l'avantage des rôles LLM est presque nul en début de carrière, puis tourne autour de 10 % à partir du niveau Mid. Le dataset ne dit pas comment la prime IA est calculée, ni si elle est comprise dans le salaire : un salaire plus élevé avec une prime plus faible n'est pas forcément contradictoire.

![Figure 7 — Analyse n° 1 : les rôles LLM sont-ils mieux payés ? Graphique, traitement et interprétation](preuves/fig_analyse_llm.png)

**Analyse 2 — Quelles compétences vont avec les meilleurs salaires ?**

- *Données* : la table de liaison `job_skills` (9 428 lignes, environ six compétences par offre), jointe aux offres filtrées.
- *Traitement* : salaire moyen des offres qui demandent la compétence, comparé au salaire moyen de toutes les offres retenues ; écart en %. Seules les compétences demandées par au moins une offre sur trente (et jamais moins de dix offres) sont gardées, car une moyenne sur quelques offres ne dit rien. Sans filtre, le seuil est de 50 offres et il reste 52 compétences sur 93. Le graphique trace les huit écarts les plus hauts et les huit plus bas, de part et d'autre de zéro ; le tableau les donne tous.
- *Résultat* : System Design (+27,7 %), Prompt Engineering (+26,4 %) et RAG (+23,8 %) en tête ; Business Analysis (−31,1 %) en bas.
- *Interprétation* : une compétence signale surtout un métier, et on ne peut pas en déduire qu'elle augmente un salaire. L'exemple le plus net : la compétence Prompt Engineering n'est demandée que par des offres de LLM Engineer (55 offres, 246 382 $ en moyenne), alors que le métier Prompt Engineer est parmi les trois moins bien payés (151 451 $).

Avec un filtre étroit, le texte change de sens ou s'efface de lui-même. Sur les 7 offres « France + Senior », l'analyse 1 annonce un écart de −13,0 % (les rôles LLM y sont moins bien payés), et l'analyse 2 indique qu'il n'y a rien à comparer : aucune compétence n'atteint dix offres.

### 9.5 Limites affichées et fonctions IA

La page ne laisse pas croire que ses résultats décrivent le marché réel. Les limites du dataset (section 2.4) sont affichées dès l'accueil et rappelées sous les analyses : dataset vraisemblablement généré (salaires plafonnés à 1,2 fois le maximum de la fourchette du métier), 58,4 % des offres datées de janvier à mars 2026 (aucun graphique ne compare 2025 et 2026 en nombre d'offres), années d'expérience sans lien avec le niveau (seul `experience_level` sert aux calculs), 82 offres « Global » affichées à part car ce n'est pas un pays. Ces trois chiffres sont recalculés sur la base par un test d'intégration à chaque PR : si le dataset change, le test échoue au lieu de laisser une phrase fausse sur la page.

Des fonctions IA complètent la page ; elles sont décrites dans l'extension E2. Côté application, elles suivent les règles du reste de la page : une réponse n'est générée que sur un clic, car Streamlit réexécute tout le script à chaque interaction et chaque clic relancerait sinon une génération de plusieurs secondes. Elle reste affichée tant que les filtres et le mode ne changent pas. Si l'IA est désactivée (`AI_ENABLED=false`), aucun bouton IA n'apparaît et aucune requête ne part ; si la gateway est absente ou ne répond pas à temps, seule la fonction demandée affiche un message, et le reste de la page est intact. Les tests d'interface vérifient chacun de ces cas.

---

## 10. Tests

### 10.1 Procédure

Toutes les vérifications passent par un `Makefile`, et les mêmes commandes tournent en local et dans l'intégration continue : un test vert en local l'est aussi en CI. `make smoke` construit la stack depuis zéro, attend les healthchecks, interroge l'application et la base, puis supprime tout (T1 à T5) ; `make test` lance les tests unitaires et les tests d'interface du dashboard sans navigateur (`AppTest`, T6) ; `make test-persistence` couvre T7 et `make test-rebuild` T8. S'y ajoutent les tests d'intégration contre un vrai MySQL, qui comparent chaque requête au même calcul refait en pandas (125 tests) ; à la version du rendu, `make test` exécute 408 tests.

### 10.2 Preuves T1 à T8

Chaque test a sa preuve dans `rapport/preuves/` : la sortie réelle de la commande, précédée d'un en-tête qui dit comment elle a été produite (date, commit, options).

| Test | Commande | Preuve | Résultat |
|---|---|---|---|
| T1 Construction | `make smoke` | `T1_build.txt` | 3 images : app 674 Mo, db 818 Mo, gateway 137 Mo |
| T2 Démarrage | `make smoke` | `T2_demarrage.txt` | Volume, réseau, 3 conteneurs ; `app` attend `db` saine |
| T3 État | `make smoke` | `T3_etat.txt` (fig. 4) | `app`, `db`, `gateway` : `healthy` |
| T4 Web | `make smoke` | `T4_web.txt`, fig. 5 | `/_stcore/health` et `/` : 200 |
| T5 Connexion | `make smoke` | `T5_connexion.txt` | MySQL 8.4.13 joint par le nom `db`, 1 500 offres lues |
| T6 Filtres | `make test` | `T6_filtres.txt`, fig. 6 | France : 66 offres, comme en SQL direct |
| T7 Persistance | `make test-persistence` | `T7_persistance.txt` | Nouveau conteneur, marqueur retrouvé |
| T8 Reconstruction | `make test-rebuild` | `T8_reconstruction.txt` | Reconstruit sans cache, 1 500 offres, 82 s |

*Tableau 10 — Preuves des tests du sujet.*

Pour T6, l'essai a été fait dans l'application réelle et recoupé en SQL direct :

```
[T6] 1. Ouverture, aucun filtre                   : 1 500 offres | moyen 194 892 $ | médian 180 000 $
[T6] 2. Pays = France                             :    66 offres | moyen 183 152 $ | médian 160 000 $
[T6] 3. + Niveau d'expérience = Senior (6-9 yrs)  :     7 offres | moyen 192 571 $ | médian 193 000 $
[T6] 4. Bouton « Réinitialiser les filtres »      : 1 500 offres | moyen 194 892 $ | médian 180 000 $
[T6] Contre-vérification : les mêmes sélections en SQL direct sur la base
[T6] Pays = France et Niveau = Senior (6-9 yrs) : 7 offres, salaire moyen 192571 $, demande 90.1
```

*Figure 8 — Test T6 : valeurs lues sur la page, puis contre-vérification en SQL (extrait de `T6_filtres.txt`).*

Pour T7, compter les lignes ne suffirait pas : si le volume était perdu, l'import initial redonnerait les mêmes 1 500 lignes. Le test écrit donc un marqueur unique, supprime le conteneur sans le volume, puis retrouve le marqueur dans le nouveau conteneur :

```
[T7] Conteneur avant : 51d2fbe540bd / après : 84f38bdb9c15
[T7] Marqueur retrouvé : 1
[T7] OK : nouveau conteneur, données conservées dans le volume
```

*Figure 9 — Test T7 : persistance des données (extrait de `T7_persistance.txt`).*

```
[T8] 1. Suppression : docker compose down -v --rmi all
[T8] 2. Reconstruction sans cache : docker compose build --no-cache
     3 images reconstruites en 58 s
[T8] 3. Démarrage : docker compose up -d --wait
     stack saine en 23 s
[T8] OK : stack reconstruite depuis zéro en 82 s, 1500 offres retrouvées
```

*Figure 10 — Test T8 : reconstruction complète (extrait de `T8_reconstruction.txt`).*

Nous utilisons `--rmi all` et non `--rmi local` : `local` ne supprime que les images sans nom, or celles du projet sont nommées ; elles auraient survécu et rien n'aurait été reconstruit. Enfin, un essai à blanc sur un clone vierge, en suivant uniquement le README, a relevé quatre écarts, corrigés depuis.

### 10.3 Intégration continue

Chaque pull request est testée automatiquement par Jenkins, sur un serveur de l'équipe (`jenkins.calixteair.fr`). Le résultat s'affiche sur la PR et **bloque la fusion** s'il est rouge.

| Étape | Quand |
|---|---|
| Lint, tests unitaires, tests d'intégration MySQL + T7 | Toujours |
| Smoke tests T1 à T5 (avec et sans IA) | Toujours |
| Scan de secrets (gitleaks) | Toujours |
| Reconstruction T8 | `dev`, `main`, tags |
| Test IA de bout en bout (E2) | `dev`, `main`, PR touchant l'IA |
| Images + scan de vulnérabilités (Trivy) | `dev`, `main` |
| Publication et déploiement (E1) | `dev`, tags |

*Tableau 11 — Étapes du pipeline Jenkins.*

![Figure 11 — Pipeline Jenkins de la branche `dev` : toutes les étapes vertes sur les derniers builds (environ 9 min 30 par build, déploiement du staging compris), rapport de couverture archivé](preuves/fig_jenkins_pipeline.png)

Trois choix méritent une explication :

- **Les builds de PR tournent sans aucun identifiant** : une PR malveillante peut exécuter du code dans la CI, mais ne peut ni publier d'image ni déployer.
- **Isolation des builds.** Les tests tournent dans un Docker dédié à la CI, et chaque build a ses propres noms de conteneurs, ports et images : deux builds simultanés ne peuvent pas se supprimer leurs données (difficulté rencontrée, voir 11.1).
- **T8 n'est pas lancé sur les PR** : sans cache, il ajoute environ une minute et demie, alors que les smoke tests prouvent déjà T1. Il tourne là où l'on livre.

---

## Extensions (hors barème)

Les trois parties suivantes dépassent le sujet. Elles ne remplacent pas la solution Docker Compose demandée : elles la réutilisent telle quelle.

## E1. CI/CD et environnements en ligne

### E1.1 Trois environnements

| | Staging | Prod Compose | Prod Kubernetes |
|---|---|---|---|
| URL | `ai-jobs-staging.calixteair.fr` (accès par identifiant) | `ai-jobs.calixteair.fr` | `ai-jobs-k8s.calixteair.fr` |
| Déclencheur | Fusion signée dans `dev` (automatique) | Tag `vX.Y.Z` signé (automatique) | `deploy.sh vX.Y.Z` (manuel) |
| Rôle | Voir chaque changement en conditions réelles | Version stable | La même version sous Kubernetes (E3) |

*Tableau 12 — Environnements en ligne.*

L'enseignant dispose d'un compte sur le staging et d'un accès en lecture à Jenkins.

### E1.2 Chaîne de livraison

```mermaid
flowchart LR
    pr["Pull request"] -->|"tests seuls,<br/>sans identifiant"| ci{{"Jenkins"}}
    ci -->|"fusion signée dans dev"| imgs["Images testées<br/>registre Harbor"]
    imgs --> staging["Staging"]
    dev["dev"] -->|"PR de release<br/>1 approbation"| main["main"]
    main -->|"tag vX.Y.Z signé"| prod["Prod Compose"]
    main -.->|"deploy.sh vX.Y.Z"| k8s["Prod Kubernetes"]
```

*Figure 12 — Chaîne de livraison, de la pull request à la production.*

Nos choix :

- **Images construites une seule fois** par la CI et publiées sur un registre privé (Harbor), avec un tag par commit : le serveur déploie exactement l'image testée, et revenir en arrière revient à redéployer le tag précédent.
- **Signatures vérifiées sur le serveur.** Seul un commit signé par le bot de revue ou par le responsable devops part en staging, et seul un tag signé part en production. C'est `stack-sync`, sur le serveur, qui vérifie la signature avant de déployer : un compte GitHub ou Jenkins compromis ne suffit pas à mettre du code en production. Une fusion faite avec le bouton de GitHub n'est donc pas déployée.
- **Secrets dans OpenBao.** Mots de passe de la base et clé OpenRouter ne passent ni par le dépôt ni par Jenkins ; ils sont écrits dans un fichier en mémoire au démarrage de la stack.
- **Isolation des environnements** (conteneurs, réseau, volume, secrets, compte de déploiement) et **retour arrière automatique** si le contrôle de santé de l'URL publique échoue après un déploiement.

Un audit final des secrets (gitleaks sur tout l'historique, `.env.example`, manifests, preuves) n'a trouvé aucune fuite.

## E2. IA intégrée au dashboard

### E2.1 Ce que voit l'utilisateur

L'IA est **facultative** et ne se déclenche que sur un clic : sans elle, le dashboard est identique.

| Où | Fonction | Contexte envoyé au modèle |
|---|---|---|
| Barre latérale | Filtrer en langage naturel | La demande et les valeurs possibles des filtres |
| Sous les indicateurs | Ce qu'il faut retenir ; Comparer au marché entier | Les indicateurs (et ceux de toutes les offres) |
| Sous chaque graphique | Expliquer ce graphique | Le seul tableau de ce graphique |
| Bas de page | Résumer la sélection, poser une question | Un extrait borné des résultats de la page |

*Tableau 13 — Fonctions IA du dashboard.*

Dans la barre latérale, l'utilisateur **choisit le backend** : « Ollama, secours OpenRouter » (par défaut), « Ollama seul » ou « OpenRouter seul », avec l'état des deux backends en direct. **Sous chaque réponse**, un libellé indique d'où elle vient : « via Ollama (qwen2.5:7b) » ou « via OpenRouter — secours, Ollama indisponible ». L'utilisateur décide ainsi si ses demandes peuvent sortir vers un service distant, et sait toujours quel modèle a répondu.

![Figure 13a — Choix du modèle dans la barre latérale et état des deux backends](preuves/fig_ia_choix_modele.png)

![Figure 13b — « Ce qu'il faut retenir » : réponse juste, avec son libellé « via Ollama (qwen2.5:7b) »](preuves/fig_ia_retenir_ollama.png)

![Figure 14 — Filtre en langage naturel : « postes seniors en France en télétravail » devient Pays = France, Niveau = Senior (6-9 yrs), Mode = Fully Remote, et les indicateurs suivent](preuves/fig_ia_filtre_nl.png)

![Figure 15 — « Expliquer ce graphique » sous le graphique des salaires par niveau d'expérience, via OpenRouter](preuves/fig_ia_expliquer.png)

### E2.2 Pourquoi une gateway

L'application ne parle jamais directement à un modèle : elle passe par la **gateway**, un petit service FastAPI à l'API compatible OpenAI, qui choisit le backend. Appeler Ollama directement aurait été plus court, mais :

- **la clé OpenRouter reste dans la gateway**, l'application ne la voit jamais. La gateway ne relaie qu'une liste fermée de champs et plafonne la longueur des réponses : la clé ne peut servir ni à un autre modèle, ni à générer sans limite ;
- **le modèle est un réglage de la gateway** : en changer ne touche pas à l'application, ce qui nous a servi deux fois (passage à `qwen2.5:7b`, remplacement du modèle OpenRouter) ;
- **le dashboard ne dépend pas de l'IA** : sans modèle joignable, la gateway reste saine et répond 503, et seule la fonction demandée affiche un message ;
- **la bascule est centralisée** : la disponibilité d'Ollama est testée en 1,5 s au plus et gardée 30 s, si bien qu'un PC éteint ne coûte ce délai qu'une fois par période. Des en-têtes indiquent le backend et le modèle qui ont répondu, d'où le libellé « via … ».

### E2.3 Où tourne le modèle

| Environnement | Ollama | Secours OpenRouter |
|---|---|---|
| Local (correcteur) | Conteneur `ollama`, `qwen2.5:0.5b`, sur CPU | Si une clé est mise dans `.env` |
| Staging, prod Compose, prod Kubernetes | `qwen2.5:7b`, sur un PC de l'équipe (GPU intégré, Vulkan) | `qwen/qwen-2.5-72b-instruct` |

*Tableau 14 — Modèles par environnement.*

Le serveur n'a pas de carte graphique : un essai sur son processeur donnait environ 27 s par réponse, en chargeant les autres services. Le modèle tourne donc sur un PC de l'équipe, dont le GPU intégré accélère le calcul, et que le serveur joint par un **réseau privé chiffré (tailnet)** ; Ollama n'est exposé qu'à ce réseau, et seul ce port est ouvert au serveur. PC éteint, le mode par défaut bascule sur OpenRouter. En local, le très petit `qwen2.5:0.5b` rend la stack autonome chez le correcteur, sans clé ni carte graphique.

### E2.4 Choix du modèle

Le premier modèle déployé était `qwen2.5-coder:7b`, une variante entraînée pour le code. Nous l'avons comparé à la version généraliste sur une même question d'analyse en français :

| Modèle | Temps de réponse | Qualité |
|---|---|---|
| `qwen2.5-coder:7b` | 20,9 s | Réponse longue, une interprétation incohérente sur les salaires |
| `qwen2.5:7b` | 16,6 s | Comparaison juste et lisible |

*Tableau 15 — Comparaison des deux modèles 7B.*

`qwen2.5:7b` a été retenu : plus rapide, plus juste, et de la même famille que le modèle de secours, donc des réponses homogènes quel que soit le chemin.

Le secours visait d'abord `qwen/qwen-2.5-7b-instruct`. En testant l'IA intégrée sur le staging, nous avons relevé une erreur 404 : OpenRouter ne servait plus ce modèle, et le secours était cassé partout sans que rien ne le signale. Nous l'avons remplacé par `qwen/qwen-2.5-72b-instruct`, même famille en plus grand, pour un coût négligeable sous la limite de requêtes (E2.5). Dans la même correction, le délai de l'application est passé de 60 à 120 s, aligné sur la gateway : au premier appel, le chargement de `qwen2.5:7b` dépassait 60 s.

### E2.5 Sécurité

- **Aucun SQL généré.** Le modèle ne reçoit que des résultats déjà calculés par MySQL ; sa réponse est affichée, jamais exécutée (un test vérifie qu'une réponse contenant `DROP TABLE jobs` n'envoie aucune requête).
- **Filtre en langage naturel par liste blanche.** C'est la seule réponse qui a un effet : du JSON renvoyé, seules les six clés connues et les valeurs présentes dans la base sont gardées. Il ne reste qu'une sélection que l'utilisateur aurait pu faire à la main, passée en paramètres liés.
- **Contextes bornés** (3 500 caractères de données, 500 pour une question) et nettoyés. Le risque d'injection de consignes est réduit sans être nul, mais le modèle n'a accès à rien d'autre, ne déclenche aucune action et ne voit aucun secret. Les réponses sont affichées sans interpréter liens, images ni HTML.
- **Coût d'OpenRouter.** La production étant publique, la gateway limite les appels à `OPENROUTER_RPM` par minute (10 par défaut), secours compris, et répond 429 au-delà.

### E2.6 Tests et mesures

Trois niveaux de tests : **unitaires** à chaque build (modes, bascule quand Ollama est éteint ou coupe en pleine réponse, liste blanche, limite de requêtes) ; **« IA indisponible »** dans `make smoke` (la gateway reste saine, le dashboard répond 200) ; **de bout en bout** avec `make test-ia`, une vraie génération par un conteneur Ollama, sans clé. Ce dernier dure 2 min 21 s au premier build Jenkins puis 36 s (modèle gardé en cache) ; dépendant de téléchargements externes, il ne tourne que sur `dev`, `main` et les PR qui touchent l'IA.

Mesures faites sur le staging le 9 décembre 2026 :

| Fonction | OpenRouter seul (`qwen-2.5-72b-instruct`) | Ollama `qwen2.5:7b` |
|---|---|---|
| Ce qu'il faut retenir | 2,1 s | — |
| Expliquer ce graphique | 4,0 s | — |
| Filtre en langage naturel | 1,6 s | 22 s |
| Comparer au marché entier | 3,5 s | — |
| Question « Quel métier paie le mieux ? » | — | 19,5 s, réponse juste (AI Solutions Architect, 251 577 $) |

*Tableau 16 — Temps de réponse mesurés sur le staging.*

Avec OpenRouter, « postes seniors en France en télétravail » a été traduit exactement en Pays = France, Niveau = Senior (6-9 yrs), Mode = Fully Remote. À froid, le premier appel à Ollama dépasse 60 s. En local, `qwen2.5:0.5b` est rapide mais se trompe souvent (il a répondu une fois LLM Engineer à la même question, et pris « seniors » pour des intitulés de métier) : d'où la mention « Réponse générée par un modèle de langage, peut contenir des erreurs ».

## E3. Bonus Kubernetes

### E3.1 Choix de Kind

Le sujet propose Minikube ou Kind. Nous avons retenu **Kind** : un nœud Kubernetes y est un simple conteneur Docker, donc rien d'autre que Docker n'est nécessaire ; le cluster se crée en moins d'une minute et se supprime sans laisser de trace. Le même outil nous a permis de déployer une seconde production sur le serveur sans modifier sa configuration réseau (E3.5).

### E3.2 Architecture

```mermaid
flowchart TB
    user([Navigateur]) -->|"localhost:30851"| svcapp

    subgraph ns["Namespace ai-jobs (cluster Kind)"]
        svcapp["Service app<br/>NodePort 30851"] --> app1["Pod app 1"]
        svcapp --> app2["Pod app 2"]
        app1 & app2 -->|"Service mysql:3306<br/>nom DNS"| svcdb["Service mysql"]
        app1 & app2 -->|"Service gateway:8000"| svcgw["Service gateway"]
        svcgw --> gw["Pod gateway"]
        svcdb --> db["Pod mysql<br/>Deployment, stratégie Recreate"]
        job["Job mysql-import<br/>image db"] -->|"Service mysql"| svcdb
        db --- pvc[("PVC mysql-data<br/>2 Gi")]
        cfg["ConfigMap ai-jobs-config<br/>Secrets ai-jobs-db, ai-jobs-llm"] -.-> app1 & app2 & gw & db
    end

    gw -.->|"Ollama (réseau privé)<br/>ou OpenRouter"| ext["Modèle de langage"]
```

*Figure 16 — Déploiement Kubernetes du projet (namespace `ai-jobs`).*

| Compose | Kubernetes |
|---|---|
| `.env` | ConfigMap `ai-jobs-config` + Secrets `ai-jobs-db`, `ai-jobs-llm` (valeurs pédagogiques dans le dépôt) |
| Service `db` + volume `mysql_data` | Deployment `mysql` + PVC `mysql-data` + Service `mysql` |
| Service `app` + port 8501 | Deployment `app` (2 répliques) + Service NodePort 30851 |
| Service `gateway` | Deployment `gateway` + Service `gateway` |
| Healthchecks | Sondes `startupProbe`, `readinessProbe`, `livenessProbe` |
| Réseau interne | NetworkPolicy : seuls les pods `app` joignent la gateway ; la base n'accepte que `app` et le Job d'import |
| Import au premier démarrage | Job `mysql-import`, rejoué à chaque déploiement |

*Tableau 17 — Correspondance entre Compose et Kubernetes.*

Les images construites par Compose sont chargées dans le nœud (`kind load docker-image`) : aucun registre n'est nécessaire. Tout le cycle passe par `make k8s-up`, `k8s-test` et `k8s-down`.

### E3.3 Choix expliqués

- **Stratégie `Recreate` pour MySQL** : la stratégie par défaut démarre le nouveau pod avant d'arrêter l'ancien, et deux MySQL écriraient dans le même volume.
- **`startupProbe` sur MySQL** : sans elle, la sonde de vie tuerait MySQL en plein import initial, en boucle.
- **Job d'import sans copie de la logique** : il utilise l'image de la base et le même script que Compose, dirigé vers le Service `mysql`, et ne peut donc pas diverger. Base complète, il ne fait rien ; base vidée ou abîmée, il réimporte. Comme un Job terminé ne se relance pas, il est supprimé puis rejoué à chaque déploiement.
- **Deux répliques de l'application**, et des **pods durcis** : non root, système de fichiers en lecture seule, aucune capacité Linux, aucun jeton d'API monté.
- **Arrêt propre** : Kubernetes envoie l'arrêt au pod en même temps qu'il le retire du Service ; au premier essai, 8 requêtes sur 122 ont échoué. Un délai de 5 s avant l'arrêt (`preStop`) supprime la coupure.

### E3.4 Validation

Les étapes du sujet sont rejouables d'une commande (`make k8s-test`). Du namespace vide au Job d'import terminé, il faut 25 s :

```
$ kubectl get nodes
ai-jobs-control-plane   Ready    control-plane   95s   v1.37.0
deployment.apps/app       2/2     2            2           53s
deployment.apps/gateway   1/1     1            1           53s
deployment.apps/mysql     1/1     1            1           53s
job.batch/mysql-import    Complete   1/1           25s        53s
```

*Figure 17 — Nœud `Ready`, déploiements disponibles et Job d'import `Complete` (extrait de `K8s_deploiement.txt`).*

```
[K8s] 12:29:30.38 suppression de app-5d85b69b4-dfrm2
[K8s] 2 pods app prêts de nouveau après 12 s
[K8s] 12:29:42.23 suppression de app-5d85b69b4-tgcks
[K8s] 2 pods app prêts de nouveau après 11 s
[K8s] sonde http://127.0.0.1:30851/_stcore/health : 123 réponse(s) 200 sur 123 pendant l'opération
```

*Figure 18 — Résilience : les deux pods `app` supprimés tour à tour sont recréés, sans aucune requête perdue (extrait de `K8s_resilience_app.txt`).*

```
[K8s] marqueur écrit : k8s-1796729396-21533 ; volumes avant : 1500/93/9428
[K8s] nouveau pod mysql-5bc469b55d-cr85b prêt après 6 s
[K8s] marqueur retrouvé : 1 ; volumes après : 1500/93/9428
[K8s] offres lues par l'app (pod app → Service mysql) : 1500
[K8s] OK : nouveau pod, mêmes données (PVC mysql-data)
```

*Figure 19 — Persistance : le pod MySQL recréé retrouve ses données sur le même PVC (extrait de `K8s_persistance_mysql.txt`).*

![Figure 20 — Dashboard servi par le cluster Kind sur http://localhost:30851](preuves/K8s_dashboard.png)

| Critère de validation du sujet | Résultat |
|---|---|
| Pods `Running`, Job `Completed` | 4 pods `Running`, Job `Complete` (fig. 17) |
| Base joignable par son nom DNS, données affichées | 1 500 offres lues via le Service `mysql` (fig. 19, 20) |
| Recréation d'un pod Streamlit supprimé | 11 à 12 s, 123 requêtes sur 123 réussies (fig. 18) |
| Persistance de la base | Nouveau pod en 6 s, marqueur retrouvé (fig. 19) |

*Tableau 18 — Validation du bonus.*

### E3.5 Seconde production sur Kubernetes

Les mêmes manifests tournent aussi sur le serveur (`ai-jobs-k8s.calixteair.fr`), à côté de la production Compose. Nous avons préféré Kind à k3s, qui aurait modifié le pare-feu du serveur et pris les ports 80 et 443, déjà utilisés : avec Kind, tout Kubernetes reste dans un conteneur, vers lequel le reverse proxy existant envoie le trafic. Un dossier `deploy/k8s/` adapte les manifests sans les dupliquer (kustomize) : vrais secrets lus dans OpenBao, volume inclus dans les sauvegardes du serveur, modèle Ollama du réseau privé. Le script `deploy.sh` crée le cluster si besoin, charge les images, applique les manifests et attend la fin du Job d'import.

Au passage à `qwen2.5:7b`, la gateway Kubernetes a continué d'utiliser l'ancien modèle : un ConfigMap modifié est bien appliqué, mais **les pods ne relisent leur configuration qu'au démarrage**. `deploy.sh` pose désormais une empreinte de la configuration lue par chaque Deployment en annotation de son modèle de pod : les pods ne sont relancés que si elle change, et jamais MySQL.

---

## 11. Difficultés

### 11.1 Conteneurisation, CI et déploiement

| Problème | Cause | Solution |
|---|---|---|
| L'application démarrait avant que la base soit prête | `depends_on` n'attend que le démarrage du conteneur | Healthcheck sur la base, vert après l'import, et `condition: service_healthy` |
| Nouveau schéma jamais appliqué en ligne | MySQL n'exécute ses scripts d'initialisation que sur un volume vide | Empreinte des scripts et des données, scripts rejoués quand elle change (8.3) |
| Builds de CI simultanés qui se gênaient | Même nom de projet Compose, mêmes ports, mêmes étiquettes d'image | Nom de projet, ports et `IMAGE_TAG` propres à chaque exécuteur |
| Dashboard bloqué sur « Please wait… » en ligne | Streamlit utilise des WebSockets, non relayés par défaut par le reverse proxy | Support WebSocket activé sur le proxy |
| Pool d'adresses Docker épuisé sur le serveur, à la release v1.1.0 | Les nombreux réseaux du serveur avaient consommé toutes les plages automatiques de Docker | Plages élargies (`default-address-pools`) et `live-restore` activé, pour redémarrer le démon Docker sans arrêter les conteneurs : aucune coupure |
| MySQL tué à l'arrêt du serveur (code 137) | `docker stop` n'attend que 10 s, le nœud Kind en demande environ 90 | Délai d'arrêt porté à 120 s |
| Configuration Kubernetes non prise en compte | Les pods ne lisent leur configuration qu'au démarrage | Empreinte de configuration (E3.5) |
| Secours OpenRouter cassé sans alerte | Modèle retiré par OpenRouter (erreur 404) | Modèle remplacé, délai de l'application porté à 120 s (E2.4) |

*Tableau 19 — Difficultés de la partie conteneurisation et déploiement.*

### 11.2 Application

| Problème | Cause | Solution |
|---|---|---|
| Montants affichés sans leur « $ » et texte déformé | Streamlit lit ce qui est entre deux « $ » comme une formule mathématique | Fonction qui protège le « $ » et test de non-régression |
| Page affichant « Base connectée » après l'arrêt de MySQL | Connexion et résultats gardés en cache | `SELECT 1` à chaque affichage, cache vidé dès que la base ne répond plus |
| Requêtes relancées pour une même sélection | L'ordre des clics changeait la clé de cache | Valeurs triées avant de former la clé |
| Le petit modèle local répétait la même phrase en boucle | `qwen2.5:0.5b` avec une température de 0,2 | Température relevée à 0,5 et réponse limitée à 350 jetons |
| Pas de médiane en SQL | MySQL n'a pas de fonction `MEDIAN()` | Fonctions de fenêtre (section 6.3), vérifiées contre pandas |
| Moyennes légèrement différentes de celles de pandas (86,9698 au lieu de 86,969827…) | Sur des entiers, `AVG()` de MySQL renvoie un décimal arrondi à 4 décimales | Conversion en `DOUBLE` avant la moyenne |
| Indicateurs tronqués sur un écran étroit (« 194 8… ») | Quatre colonnes de largeur égale | Rangée qui passe à la ligne : chaque indicateur garde sa largeur |
| Tests d'interface qui s'influençaient entre eux | Le cache de Streamlit est commun à tout le processus de test | Caches vidés avant chaque test |

*Tableau 20 — Difficultés de la partie application.*

La plupart de ces difficultés viennent du fonctionnement de Streamlit, qui réexécute tout le script à chaque clic : ce qui doit survivre d'un affichage à l'autre (connexion, résultats, réponses de l'IA) a dû être gardé explicitement, puis invalidé au bon moment.

### 11.3 Données

> [À compléter par @OutSar : difficultés rencontrées sur l'exploration, le nettoyage et l'import]

---

## 12. Conclusion

### 12.1 Bilan

L'application répond au sujet : un dashboard Streamlit et une base MySQL dans deux conteneurs distincts, reliés par nom de service, orchestrés par Docker Compose, avec des données persistantes. La base est alimentée automatiquement à partir d'un nettoyage tracé ; le dashboard propose les indicateurs, filtres et visualisations demandés et deux analyses originales. Les tests T1 à T8 sont automatisés et prouvés ; la reconstruction complète prend 82 s. Au-delà du sujet, le projet est déployé en ligne avec une chaîne de livraison signée, propose une IA facultative qui ne génère jamais de SQL, et tourne aussi sous Kubernetes.

Le principal enseignement, côté conteneurisation, est qu'un conteneur « démarré » n'est pas un service « prêt » : la plupart de nos difficultés (ordre de démarrage, import non rejoué, configuration non relue, requêtes perdues pendant un arrêt de pod) venaient de cet écart, et les healthchecks, sondes et empreintes de configuration ont été nos principaux outils pour le combler.

Côté application, le choix le plus utile a été de laisser tous les calculs à MySQL et de séparer l'interface du reste du code. Chaque requête a pu être vérifiée contre un calcul indépendant en pandas, et chaque phrase d'interprétation est recalculée à partir des données filtrées plutôt qu'écrite à l'avance : le dashboard ne peut pas afficher un texte qui contredit ses propres graphiques.

### 12.2 Améliorations possibles

- Déployer la production Kubernetes automatiquement au même moment que la production Compose, au lieu du script manuel.
- Alléger l'image de l'application (674 Mo, surtout pandas et Plotly).
- Donner à l'application un utilisateur MySQL en lecture seule : elle n'envoie que des `SELECT`, mais son compte a tous les droits sur sa base.
- Surveiller le modèle de secours (un appel de contrôle dans la CI aurait détecté plus tôt son retrait) et mesurer la qualité des réponses de l'IA sur un jeu de questions de référence.
- Garder l'historique d'une conversation avec l'assistant : aujourd'hui, chaque question repart du seul contexte de la page.
- Ajouter une analyse dans le temps à partir de `posting_period`, en proportions et non en nombre d'offres, à cause du déséquilibre entre 2025 et 2026.
- Tester l'affichage dans un vrai navigateur (thème sombre, écran étroit), aujourd'hui vérifié à la main.

> [À compléter par @OutSar : bilan et pistes de sa partie]

---

## Annexes

### A.1 Commandes utilisées

```bash
# Lancement, arrêt, reconstruction (README §1 et §2)
cp .env.example .env && docker compose up --build    # dashboard sur http://localhost:8501
docker compose ps                                    # état des conteneurs
docker compose logs -f app                           # requêtes envoyées et leur durée
docker compose down                                  # arrêt, données conservées
docker compose down -v                               # arrêt et suppression des données
docker compose stop db && docker compose start db    # essai du message « base injoignable »

# Tests
make lint test test-int     # style, tests unitaires et d'interface, intégration MySQL
make smoke                  # T1 à T5 et IA indisponible
make test-persistence       # T7
make test-rebuild           # T8
make test-ia                # IA de bout en bout (profil ia)

# Kubernetes (bonus)
make k8s-up                 # cluster Kind, images chargées, manifests appliqués
make k8s-test               # Job d'import, résilience, persistance
kubectl get nodes
kubectl get pods,services,pvc -n ai-jobs
kubectl describe pod <pod> -n ai-jobs
kubectl logs <pod> -n ai-jobs
kubectl delete pod <pod-app> -n ai-jobs      # résilience
make k8s-down
```

### A.2 Dockerfile de l'application

```dockerfile
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

RUN useradd --create-home --uid 10001 app
COPY --chown=app:app app/ .
USER app

EXPOSE 8501

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=5 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4)"]

CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
```

### A.3 Extrait de `compose.yaml` (service `app`)

```yaml
  app:
    build: .
    image: ai-jobs-app:${IMAGE_TAG:-local}
    environment:
      DB_HOST: ${DB_HOST:-db}            # nom du service, résolu par le DNS du réseau backend
      DB_NAME: ${MYSQL_DATABASE:?Variable manquante, voir .env.example}
      DB_USER: ${MYSQL_USER:?Variable manquante, voir .env.example}
      DB_PASSWORD: ${MYSQL_PASSWORD:?Variable manquante, voir .env.example}
      LLM_GATEWAY_URL: http://gateway:8000
    ports:
      - "${APP_PORT:-8501}:8501"         # seul port publié de la stack
    networks: [backend]
    depends_on:
      db:
        condition: service_healthy       # attend la fin de l'import
    restart: unless-stopped
```

### A.4 Organisation du dépôt

```
app/                  application Streamlit (code, prompts de l'IA)
database/             Dockerfile de la base, scripts d'initialisation et d'import, requêtes de référence
pipeline/             exploration et nettoyage du dataset
gateway/              gateway LLM (FastAPI) et son Dockerfile
k8s/                  manifests Kubernetes (bonus)
deploy/               adaptations pour le staging, la production et la production Kubernetes
tests/                tests unitaires, d'interface et d'intégration
scripts/              scripts de test (smoke, persistance, reconstruction, IA, Kubernetes)
docs/                 cadrage, documentation des données, mise en place du serveur
rapport/preuves/      preuves des tests T1 à T8 et du bonus Kubernetes
Dockerfile  compose.yaml  .env.example  Makefile  Jenkinsfile  README.md
```

### A.5 Documents de référence

- `docs/data/exploration_dataset.md`, `decisions_nettoyage.md`, `journal_nettoyage.md` : exploration, décisions et trace du nettoyage.
- `docs/data/schema_base.md` : modèle complet de la base et justification de MySQL.
- `docs/data/requetes_dashboard.md` : requêtes de référence et calcul de la médiane.
- `README.md` : procédure complète de lancement, d'arrêt et de reconstruction.
