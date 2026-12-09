# Rapport — partie DevOps (brouillon)

> Brouillon des sections du rapport qui relèvent de la zone devops : conteneurisation, Docker Compose,
> tests automatisés, CI/CD et environnements, assistant IA (Ollama), bonus Kubernetes.
> Numérotation alignée sur la trame du sujet (§15). Les autres zones complètent leurs sections ;
> la mise en page finale se fait dans le PDF. Les emplacements `[Figure …]` sont les captures à insérer.

---

## 3. Architecture

### 3.1 Vue d'ensemble

L'application est découpée en services indépendants, chacun dans son conteneur, reliés par un réseau Docker interne :

```
                    ┌──────────────────────── réseau interne « backend » ────────────────────────┐
Navigateur ──8501──►│  app (Streamlit) ──db:3306──► db (MySQL 8.4) ── volume mysql_data             │
                    │        │                                                                    │
                    │        └──gateway:8000──► gateway (FastAPI) ──ollama:11434──► ollama (profil ia)│
                    └───────────────────────────────────────│────────────────────────────────────┘
                                                            └──► OpenRouter (HTTPS, secours facultatif)
```

[Figure 1 : schéma d'architecture — à redessiner proprement pour le PDF]

| Conteneur | Rôle | Pourquoi un conteneur à part |
|---|---|---|
| `app` | Dashboard Streamlit : lit la base, calcule et affiche KPI, filtres, graphiques | Exigé par le sujet ; peut être relancé ou mis à l'échelle sans toucher aux données |
| `db` | MySQL 8.4, schéma et données importées | Exigé par le sujet ; son cycle de vie (données persistantes) est différent de celui du code |
| `gateway` | Point d'entrée unique vers les modèles de langage | Isole les clés d'API et le choix du modèle : l'application ne connaît qu'une URL interne |
| `ollama` | Petit modèle local, facultatif (profil `ia`) | Image lourde (5 Go) : activable ou non sans changer le reste |

### 3.2 Flux

1. **Au build** : le CSV brut est nettoyé par `pipeline/cleaning.py` dans une étape intermédiaire de l'image `db`. Le résultat (CSV nettoyés) et les scripts SQL sont copiés dans l'image.
2. **Au premier démarrage** de `db` : MySQL exécute les scripts d'initialisation (création des tables, import). Le healthcheck ne passe au vert qu'une fois l'import terminé.
3. **Ensuite** : `app` démarre (elle attend que `db` soit saine), se connecte à `db:3306` **par le nom du service**, jamais par une adresse IP, et n'interroge plus que la base. Le CSV n'est jamais lu par le dashboard.
4. **Assistant IA** : `app` envoie ses questions à `gateway:8000`, qui choisit le modèle (Ollama ou OpenRouter).

Seul le port 8501 de `app` est publié sur la machine hôte : la base et la gateway ne sont joignables que depuis le réseau interne.

---

## 7. Dockerfile

Le projet construit trois images. Celle de l'application est décrite en détail, les deux autres en résumé.

### 7.1 Image de l'application (`Dockerfile`)

| Instruction | Choix | Pourquoi |
|---|---|---|
| `FROM python:3.12-slim` | Python officiel sur Debian minimale | Plus léger que l'image complète (pas de compilateurs ni de documentation). Préférée à Alpine : pandas et cryptography fournissent des paquets précompilés pour Debian (glibc), pas pour Alpine (musl), où il faudrait tout compiler |
| `ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 …` | Variables d'environnement | Pas de fichiers `.pyc` inutiles, logs affichés immédiatement par `docker logs`, pas de cache pip dans l'image, pas de statistiques d'usage envoyées par Streamlit |
| `COPY requirements.txt .` puis `RUN pip install -r requirements.txt` | Dépendances **avant** le code | Docker réutilise une couche tant que ce qu'elle copie ne change pas : modifier le code ne réinstalle pas les dépendances (build de quelques secondes au lieu de plusieurs minutes) |
| `RUN useradd --uid 10001 app` + `USER app` | Utilisateur sans privilèges | Un processus compromis dans le conteneur ne serait pas root |
| `COPY --chown=app:app app/ .` | Seul le dossier `app/` est copié | L'image ne contient ni tests, ni données, ni documentation ; le `.dockerignore` exclut en plus du contexte de build `.env`, `.git`, l'environnement virtuel, les caches, les tests et la documentation |
| `EXPOSE 8501` | Port de Streamlit | Documente le port écouté (la publication se fait dans Compose) |
| `HEALTHCHECK … /_stcore/health` | Point de santé natif de Streamlit | Docker sait si l'application répond vraiment, pas seulement si le processus existe. Vérifié avec Python, déjà présent : aucun outil (curl) à ajouter |
| `CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", …]` | Forme tableau (exec) | Streamlit est le processus principal et reçoit directement le signal d'arrêt (arrêt propre). `0.0.0.0` : écoute sur l'interface du conteneur, sinon il serait injoignable depuis l'hôte |

Taille obtenue : 674 Mo, dont l'essentiel vient des bibliothèques de données (pandas, plotly, Streamlit).

### 7.2 Image de la base (`database/Dockerfile`)

- **Construction en deux étapes** (multi-stage) : une première image Python nettoie le CSV, la seconde part de `mysql:8.4` et ne récupère que le résultat. Ni Python ni pandas ne finissent dans l'image de la base.
- **`mysql:8.4`** : version LTS (support long), épinglée pour que le build soit reproductible.
- Les données et scripts sont **dans l'image** plutôt que montés depuis le dépôt : l'image est autonome, c'est elle qui est publiée puis déployée sur le serveur, sans aucun fichier à copier à côté.
- **Durcissement** : le scanner de vulnérabilités (Trivy) signalait des failles critiques dans deux outils inutiles ici (MySQL Shell et `gosu`). Ils sont supprimés et le conteneur tourne directement sous l'utilisateur `mysql`.
- Un **healthcheck** propre (`db-healthcheck`) n'est vert qu'après l'import : c'est ce qui permet à Compose de faire attendre l'application.

### 7.3 Image de la gateway (`gateway/Dockerfile`)

Même principe que l'application (`python:3.12-slim`, dépendances d'abord, utilisateur non root, healthcheck sur `/health`), pour une image de 137 Mo.

---

## 8. Docker Compose

`compose.yaml` décrit toute la stack : `cp .env.example .env` puis `docker compose up --build` suffisent.
Les réponses aux questions du sujet (§10.1) :

| Élément | Choix | Justification |
|---|---|---|
| **Services** | `app`, `db`, `gateway`, et `ollama` en option | Un service par responsabilité (voir §3) |
| **Build / image** | `app`, `db` et `gateway` sont **construits** localement (`build:`) ; `ollama` utilise une **image existante** (`ollama/ollama:0.40.11`, épinglée) | Les trois premiers contiennent notre code ou nos données ; Ollama n'a besoin d'aucune adaptation |
| **Ports** | Seul `8501` (application) est publié, réglable par `APP_PORT` | La base et la gateway n'ont pas à être joignables depuis l'extérieur : moins de surface d'attaque, pas de conflit avec un MySQL local |
| **Réseau** | Réseau `backend` créé par Compose ; les services se joignent par leur **nom** (`db`, `gateway`, `ollama`) | Le DNS interne de Docker résout ces noms ; les adresses IP changent à chaque recréation, les noms jamais |
| **Volumes** | Volume nommé `mysql_data` sur `/var/lib/mysql` ; `ollama_models` pour le modèle | Les données survivent à `docker compose down` (test T7) ; le modèle n'est téléchargé qu'une fois |
| **Variables** | Toutes dans `.env`, modèle fourni dans `.env.example` (valeurs factices) ; syntaxe `${VAR:?message}` pour les variables obligatoires | Aucun paramètre en dur dans le code ; une variable oubliée arrête Compose avec un message clair au lieu d'une erreur de connexion obscure |
| **Dépendances** | `depends_on: db: condition: service_healthy` | `depends_on` seul n'attend que le **démarrage** du conteneur, pas que MySQL soit prêt. Avec le healthcheck, l'application démarre une fois la base initialisée et importée |
| **Redémarrage** | `restart: unless-stopped` | Relance automatique après un plantage ou un redémarrage de la machine, mais pas après un arrêt volontaire |
| **Ressources** | `ollama` limité à 2 CPU et 2 Go de RAM | Un modèle de langage ne doit pas pouvoir saturer la machine du correcteur |

[Figure 2 : `docker compose ps` avec les trois services `healthy`]

### 8.1 Rejouer le schéma sur une base existante

MySQL n'exécute ses scripts d'initialisation que si le volume est **vide**. Sur un serveur où la base existe déjà, une nouvelle version du schéma ou des données ne serait donc jamais appliquée. L'image `db` calcule une empreinte de ses scripts et des données ; si elle a changé depuis le dernier démarrage, les scripts sont rejoués (`database/bin/schema-sync.sh`). Pas d'outil de migration : la base est entièrement dérivée du CSV, aucune donnée saisie n'est à conserver.

---

## 10. Tests (automatisation)

### 10.1 Des commandes identiques en local et en CI

Toutes les vérifications passent par un `Makefile`. Le même `make smoke` tourne sur le poste d'un membre et dans la CI : un test vert en local l'est aussi en CI, et inversement.

| Commande | Contenu | Tests du sujet |
|---|---|---|
| `make lint` | Style du code (ruff) | — |
| `make test` | Tests unitaires (pytest) et tests d'interface du dashboard (`AppTest`) | **T6** |
| `make test-int` | Tests d'intégration contre un vrai MySQL en conteneur | T5 (requêtes) |
| `make test-persistence` | Écrit une donnée, `down`, `up`, vérifie qu'elle est revenue dans un **nouveau** conteneur | **T7** |
| `make smoke` | Construit toute la stack depuis zéro, attend les healthchecks, interroge l'application et la base, puis supprime tout | **T1 à T5** |
| `make test-rebuild` | Supprime conteneurs, volume et images (`down -v --rmi all`), reconstruit sans cache, vérifie les 1 500 offres et la réponse de l'application | **T8** |

Chaque test du sujet a sa preuve dans `rapport/preuves/` : la sortie réelle de la commande, avec un en-tête qui dit comment elle a été produite.

| Test | Preuve | Résultat |
|---|---|---|
| T1 Construction | `T1_build.txt` | 3 images construites (app 674 Mo, db 818 Mo, gateway 137 Mo) |
| T2 Démarrage | `T2_demarrage.txt` | volume, réseau et 3 conteneurs créés ; `app` attend que `db` soit saine |
| T3 État | `T3_etat.txt` | `app`, `db`, `gateway` : `healthy` |
| T4 Web | `T4_web.txt`, `T4_dashboard.png` | `/_stcore/health` et `/` : 200 ; capture du dashboard |
| T5 Connexion | `T5_connexion.txt` | MySQL 8.4.13 joint par le nom `db`, 1 500 offres lues ; gateway jointe par `gateway` |
| T6 Filtres | `T6_filtres.txt`, `T6_filtre_france.png` | Pays = France : 66 offres, mêmes valeurs qu'en SQL direct |
| T7 Persistance | `T7_persistance.txt` | nouveau conteneur, marqueur retrouvé dans le volume |
| T8 Reconstruction | `T8_reconstruction.txt` | images, volume et conteneurs supprimés, rebuild sans cache, 1 500 offres réimportées, en 82 s |

Extrait de la preuve T8 (`rapport/preuves/T8_reconstruction.txt`) :

```
[T8] 1. Suppression : docker compose down -v --rmi all
     images supprimées : ai-jobs-gateway:preuve ai-jobs-app:preuve ai-jobs-db:preuve
[T8] 2. Reconstruction sans cache : docker compose build --no-cache
     3 images reconstruites en 58 s
[T8] 3. Démarrage : docker compose up -d --wait
     stack saine en 23 s
[T8] 4. Données réimportées depuis le CSV
     1500 offres dans la table jobs
[T8] OK : stack reconstruite depuis zéro en 82 s, 1500 offres retrouvées
```

`--rmi all` et non `--rmi local` : `local` ne supprime que les images sans nom, or celles du projet sont nommées (`ai-jobs-app:local`…) ; elles survivraient et rien ne serait vraiment reconstruit.

[Figure 3 : capture du dashboard, `rapport/preuves/T4_dashboard.png`]

### 10.2 Intégration continue (Jenkins)

Chaque pull request est testée automatiquement par Jenkins (serveur de l'équipe, `jenkins.calixteair.fr`). Le résultat apparaît sur la PR et **bloque le merge** s'il est rouge.

| Étape | Rôle |
|---|---|
| Lint, tests unitaires | Qualité et logique du code |
| Tests d'intégration MySQL + T7 | Schéma, import et requêtes sur une vraie base ; persistance |
| Smoke tests T1 à T5 | La stack complète se construit et fonctionne ; sans IA, la gateway répond 503 et le dashboard reste en ligne |
| Reconstruction T8 | (branches `dev`, `main` et tags) Rebuild sans cache, 1 500 offres réimportées |
| Test IA (Ollama) | (`dev`, `main` et PR qui touchent l'IA) Une vraie génération par la gateway, voir l'extension 2 |
| Scan de secrets (gitleaks) | Aucun mot de passe ou clé commité par erreur |
| Images + scan Trivy | (branches `dev` et `main`) Vulnérabilités connues dans les images |
| Publication + déploiement | (`dev` et tags) Voir l'extension 1 |

Les builds de PR tournent **sans aucun identifiant** : une PR malveillante ne peut ni publier d'image ni déployer.
Les conteneurs de test tournent dans un Docker isolé (Docker-in-Docker), avec un nom de projet et des ports propres à chaque exécuteur, pour que deux builds simultanés ne se gênent pas.
T8 n'est pas lancé sur les PR : sans cache, il retélécharge tous les paquets Python et ajoute environ 1 min 30 au build (82 à 109 s mesurés en local), alors que les smoke tests vérifient déjà la construction (T1) à chaque PR. Il tourne là où l'on livre (`dev`, `main`, tags), avec des images au tag propre à l'exécuteur (`IMAGE_TAG`) : `--rmi all` ne peut pas supprimer celles d'un autre build.

[Figure 4 : vue du pipeline dans Jenkins]

---

## Extension 1 — CI/CD et environnements en ligne

> Hors barème (cadrage §2.2). À placer après les tests ou en annexe selon la place.

### E1.1 Trois environnements

| | Staging | Prod Compose | Prod Kubernetes |
|---|---|---|---|
| URL | `ai-jobs-staging.calixteair.fr` (accès par identifiant) | `ai-jobs.calixteair.fr` | `ai-jobs-k8s.calixteair.fr` |
| Déclencheur | merge signé dans `dev` (automatique) | tag `vX.Y.Z` signé (automatique) | `deploy.sh vX.Y.Z` (manuel) |
| Rôle | Voir chaque changement en conditions réelles avant la release | Version stable | Bonus : la même version sur Kubernetes |

### E1.2 Chaîne de livraison

```
PR ──► Jenkins (tests seuls) ──► merge signé dans dev ──► Jenkins : tests, images, scan Trivy
   ──► registre d'images (Harbor) ──► déploiement staging ──► contrôle de santé de l'URL publique
dev ──► PR de release (1 approbation) ──► main ──► tag vX.Y.Z signé ──► déploiement prod
```

Choix et raisons :
- **Images construites une seule fois par la CI** et publiées sur un registre privé (Harbor), avec un tag par commit : le serveur déploie exactement l'image testée, et un retour arrière consiste à redéployer le tag précédent.
- **Signatures** : seul un commit signé par le bot de revue ou par le responsable devops part en staging, et seul un tag signé part en production. Le serveur vérifie lui-même la signature avant de déployer : un compte GitHub ou Jenkins compromis ne suffit pas à mettre du code en production.
- **Secrets** : les mots de passe de la base et la clé OpenRouter sont dans un gestionnaire de secrets (OpenBao) sur le serveur. Ils sont écrits dans un fichier en mémoire au démarrage de la stack ; ils ne passent ni par le dépôt ni par Jenkins.
- **Isolation** : chaque environnement a ses conteneurs, son réseau, son volume, ses secrets et son compte de déploiement. La clé de déploiement du staging ne peut pas toucher la production.
- **Retour arrière automatique** : si le contrôle de santé échoue après un déploiement, la version précédente est remise en place.

[Figure 5 : les trois URL ouvertes, ou la pastille d'état du README]

---

## Extension 2 — Assistant IA (gateway et Ollama)

### E2.1 Pourquoi une gateway

L'application ne parle jamais directement à un modèle. Elle envoie ses requêtes à un petit service, la **gateway**, qui expose une API compatible OpenAI et choisit où les envoyer :

| Mode | Comportement |
|---|---|
| `auto` (défaut) | Ollama (modèle local) s'il répond, sinon OpenRouter (service en ligne) |
| `ollama` | Ollama uniquement ; s'il est indisponible, erreur 503 explicite |
| `openrouter` | OpenRouter directement |

Raisons :
- **Le dashboard ne dépend pas de l'IA** : sans modèle disponible, la gateway reste saine et répond 503, et le reste du dashboard fonctionne normalement (l'assistant de l'interface affiche alors un message ; partie app, §9.7).
- **La clé OpenRouter reste dans la gateway** : l'application ne la voit jamais. La gateway ne relaie qu'une liste fermée de champs et plafonne la longueur des réponses : la clé ne peut pas servir à interroger un autre modèle ou à générer des réponses sans limite.
- **Le modèle est un réglage d'environnement** : passer d'un modèle à un autre ne demande aucune modification de l'application.

### E2.2 Où tourne le modèle

| Environnement | Modèle | Où |
|---|---|---|
| Local (correcteur) | `qwen2.5:0.5b` | conteneur `ollama` du profil `ia` : petit, tourne sur CPU, aucune clé nécessaire |
| Staging et prods | `qwen2.5:7b` | Ollama d'un PC de l'équipe (carte graphique), joint par un réseau privé chiffré (tailnet), OpenRouter en secours |

Le serveur n'a pas de carte graphique : un essai de modèle sur son processeur avait donné environ 27 secondes par réponse, en chargeant fortement les autres services. Le modèle tourne donc sur un PC équipé d'un GPU, que le serveur joint par le réseau privé. Ollama n'y écoute que localement, n'est exposé qu'à ce réseau, et les règles d'accès n'ouvrent au serveur que ce seul port. Quand le PC est éteint, le mode `auto` bascule sur OpenRouter.

### E2.3 Choix du modèle

Le premier modèle déployé était `qwen2.5-coder:7b`, une variante entraînée pour le code. Comparaison sur une même question d'analyse en français (trois métiers, leur nombre d'offres et leur salaire médian, à interpréter en trois phrases pour un étudiant) :

| Modèle | Temps de réponse | Qualité |
|---|---|---|
| `qwen2.5-coder:7b` | 20,9 s | réponse longue, une interprétation incohérente sur les salaires |
| `qwen2.5:7b` (instruct) | **16,6 s** | comparaison juste et lisible |

`qwen2.5:7b` a été retenu : plus rapide, plus juste sur du texte, et de la même famille que le modèle de secours sur OpenRouter, donc des réponses homogènes quel que soit le chemin. Le secours visait d'abord `qwen/qwen-2.5-7b-instruct` ; OpenRouter a cessé de le servir en décembre 2026 (erreur 404 relevée sur le staging), il est remplacé par `qwen/qwen-2.5-72b-instruct`, même famille en plus grand, pour un coût négligeable sous la limite `OPENROUTER_RPM`.

### E2.4 Tests de l'intégration IA

Trois niveaux, du plus rapide au plus réaliste :

| Test | Commande | Ce qui est vérifié | Quand en CI |
|---|---|---|---|
| Unitaires (backends simulés) | `make test` | Les trois modes, la bascule `auto` d'Ollama vers OpenRouter (Ollama éteint, modèle absent, erreur ou coupure pendant la requête), les 503 sans backend, la liste blanche des champs, le plafond `max_tokens`, le cache de la sonde | chaque build |
| IA indisponible | `make smoke` | Stack sans Ollama ni clé : la gateway reste `healthy`, répond 503 en modes `ollama` et `auto`, le dashboard répond toujours 200 | chaque build |
| IA de bout en bout | `make test-ia` | Gateway + conteneur Ollama (`qwen2.5:0.5b`), sans clé : Ollama vu disponible, puis une génération en mode `ollama` qui répond 200 avec l'en-tête `X-LLM-Backend: ollama` | `dev`, `main`, PR qui touchent l'IA |

Durées mesurées de `make test-ia` (processeur seul) :

| Situation | Jenkins | Poste local |
|---|---|---|
| Tout premier lancement (image `ollama/ollama` de 5 Go + modèle) | 2 min 21 s | ~16 min (connexion plus lente) |
| Image présente, modèle à télécharger (~400 Mo) | — | 35 s |
| Modèle en cache | **36 s** | 22 s (dont 2 à 3 s de génération) |

Sur un build de PR qui le lance, le pipeline passe ainsi d'environ 2 min 15 s à 2 min 50 s pour l'ensemble des tests (modèle en cache). L'étape « IA indisponible » ajoutée au smoke dure moins d'une seconde.

Choix :
- **Cache du modèle** : le modèle est gardé dans le volume Docker du test (`ai-jobs-ia-<exécuteur>_ollama_models`), que le test ne supprime pas. Dans Jenkins, ce volume reste dans le démon Docker isolé d'un build à l'autre : seul le premier build de chaque exécuteur télécharge l'image et le modèle. Un volume par exécuteur évite que deux builds simultanés écrivent le même modèle.
- **Pas à chaque PR** : le premier lancement peut durer plusieurs minutes, et il dépend de deux téléchargements externes (Docker Hub, registre d'Ollama). Le test réel tourne sur `dev` et `main` (avant le staging), et sur les PR qui modifient ce dont il dépend ; les autres PR gardent les tests unitaires et le test « IA indisponible », qui ne coûte qu'une seconde dans le smoke.
- **Aucun port publié, aucune clé** : le test ne lance que la gateway et Ollama, et interroge la gateway depuis son propre conteneur. Deux builds ne se disputent aucun port, et aucune requête ne part vers OpenRouter.

---

## Bonus — Kubernetes

### B.1 Choix de Kind

Le sujet propose Minikube ou Kind. **Kind** a été retenu : un nœud Kubernetes y est un simple conteneur Docker, donc rien d'autre que Docker n'est nécessaire, le cluster se crée en moins d'une minute et se supprime sans laisser de trace. Le même outil a permis de déployer une seconde production sur le serveur sans modifier sa configuration réseau (§B.6).

### B.2 Étapes du sujet

| Étape | Réalisation |
|---|---|
| 1. Environnement | `kind` et `kubectl` installés ; tout le cycle passe par `make k8s-up`, `make k8s-status`, `make k8s-down` |
| 2. Cluster | `k8s/kind-config.yaml` : un nœud, port 30851 publié sur `127.0.0.1` uniquement. Nœud `Ready` |
| 3. Image | Images construites par Compose puis chargées dans le nœud avec `kind load docker-image` : pas besoin de registre |
| 4. Namespace | `ai-jobs` (`namespace.yaml`) |
| 5. Base | Deployment `mysql` (stratégie `Recreate`), PVC `mysql-data` (2 Gi), Service interne `mysql`, ConfigMap et Secret |
| 6. Streamlit | Deployment `app` (2 répliques), paramètres de connexion depuis le ConfigMap et le Secret |
| 7. Service Web | Service `NodePort` 30851, adapté à un cluster local sans load balancer |
| 8. Import | Job `mysql-import` (`import-job.yaml`) : il tourne dans l'image `db` et rejoue **la même logique d'import** que la base (mêmes scripts, mêmes CSV), contre le Service `mysql`. Idempotent : il ne fait rien sur une base complète et réimporte une base vidée. Terminé en `Completed` |
| 9. Tests | 4 pods `Running` + le Job `Completed`, connexion app → base par le nom DNS `mysql`, dashboard accessible avec ses 1 500 offres |
| 10. Résilience | Les deux pods applicatifs supprimés tour à tour → recréés par le Deployment en 11-12 s, dashboard sans aucune coupure |
| 11. Persistance | Pod de base supprimé → nouveau pod en 6 s sur le même PVC, données intactes (marqueur retrouvé) |

Les étapes 8 à 11 sont rejouables d'une commande : `make k8s-test` (`scripts/k8s-resilience.sh`). Sorties réelles : `rapport/preuves/K8s_deploiement.txt`, `K8s_import_job.txt`, `K8s_resilience_app.txt`, `K8s_persistance_mysql.txt`.

[Figure 6 : `kubectl get pods,svc,pvc -n ai-jobs` (K8s_deploiement.txt)]
[Figure 7 : suppression d'un pod `app` et sa recréation (K8s_resilience_app.txt)]
[Figure 8 : données présentes après recréation du pod `mysql` (K8s_persistance_mysql.txt)]
[Figure 9 bis : dashboard servi par le cluster, http://localhost:30851 (K8s_dashboard.png)]

### B.3 Correspondance Compose → Kubernetes

| Compose | Kubernetes |
|---|---|
| `.env` | ConfigMap `ai-jobs-config` + Secrets `ai-jobs-db`, `ai-jobs-llm` (valeurs pédagogiques dans le dépôt) |
| service `db` + volume `mysql_data` | Deployment `mysql` + PVC `mysql-data` + Service `mysql` |
| service `app` + port 8501 | Deployment `app` (2 répliques) + Service NodePort |
| service `gateway` | Deployment `gateway` + Service `gateway` |
| healthcheck | `startupProbe` (laisse le temps à l'import), `readinessProbe`, `livenessProbe` |
| réseau interne | NetworkPolicy : seuls les pods `app` joignent la gateway ; la base n'accepte que `app` et le Job d'import |
| import au premier démarrage | Job `mysql-import` (même image que la base), rejoué à chaque déploiement |

### B.4 Choix expliqués

- **`Recreate` pour MySQL** : avec la stratégie par défaut (`RollingUpdate`), Kubernetes démarrerait le nouveau pod avant d'arrêter l'ancien, et deux MySQL écriraient dans le même volume. `Recreate` arrête d'abord l'ancien.
- **`startupProbe`** : l'import initial prend du temps. Sans elle, la sonde de vie tuerait MySQL en plein import, en boucle.
- **Deux répliques de l'application** : la suppression d'un pod (test de résilience) ne coupe pas le service.
- **Sécurité des pods** : utilisateur non root, système de fichiers en lecture seule (avec de petits dossiers temporaires en mémoire), aucune capacité Linux, aucun jeton d'API Kubernetes monté. Un pod compromis ne peut ni modifier son image ni piloter le cluster.
- **Job d'import sans copie de la logique** : le Job utilise l'image de la base et appelle le même script de synchronisation que celle-ci (`schema-sync.sh`), simplement dirigé vers le Service `mysql` au lieu du serveur local. Il ne peut donc pas diverger de l'import de Compose. Il passe par le Service, qui n'envoie le trafic qu'à un pod MySQL prêt, c'est-à-dire après l'import que la base fait elle-même au premier démarrage : jamais deux imports en même temps. Il compare ensuite le nombre de lignes de chaque table à celui des CSV : base complète, il ne fait rien (aucun doublon) ; base vidée ou abîmée, il réimporte.
- **Cycle de vie du Job** : un Job terminé ne se relance pas et son modèle est figé (une nouvelle image ferait échouer l'apply). `make k8s-up` et le script de déploiement du serveur le suppriment donc avant d'appliquer les manifests : chaque déploiement le rejoue, puis attend qu'il soit `Completed` (un import en échec fait échouer le déploiement). `make k8s-import` le relance seul.
- **Job durci comme les autres pods** : utilisateur sans droit (uid 10001, seulement dans le groupe `mysql` pour lire les CSV), racine en lecture seule, aucune capacité, pas de jeton d'API, ressources bornées, 3 tentatives et 15 min au plus.
- **Arrêt propre des pods applicatifs** : à la suppression d'un pod, Kubernetes envoie l'arrêt en même temps qu'il retire le pod du Service ; pendant une à deux secondes, des requêtes y arrivaient encore et échouaient (8 sur 122 lors du premier test). Un délai de 5 s avant l'arrêt (`preStop`) supprime cette coupure.
- **`enableServiceLinks: false`** : Kubernetes injecte par défaut des variables pour chaque Service ; avec un Service nommé `mysql`, il créait `MYSQL_PORT=tcp://…`, que l'image MySQL interprète à tort.

### B.5 Résultats des tests

| Test | Résultat |
|---|---|
| 4 pods `Running` (2 `app`, `gateway`, `mysql`) et Job `mysql-import` `Completed` | OK (25 s depuis un cluster vide) |
| L'app joint `mysql` par son nom DNS et lit les données | OK : 1 500 offres, dashboard affiché |
| Job relancé sur une base complète | rien réimporté, toujours 1 500 / 93 / 9 428 lignes (aucun doublon) |
| Job relancé après suppression des liaisons et de 500 offres | base réimportée : 1 500 / 93 / 9 428 |
| Pod de test avec le label du Job / sans label autorisé vers MySQL | joignable / **bloqué** par la NetworkPolicy |
| La base essaie de joindre la gateway | **bloqué** par la NetworkPolicy, comme prévu |
| Suppression des deux pods `app` tour à tour | recréés en 11-12 s ; 123 requêtes sur 123 réussies pendant l'opération |
| Suppression du pod `mysql` | nouveau pod en 6 s, même PVC, marqueur retrouvé, rien réimporté |
| Suppression du cluster entier puis redéploiement (prod du serveur) | données intactes : le volume est un dossier du serveur, hors du cluster |

### B.6 Une seconde production sur Kubernetes

Les mêmes manifests tournent aussi sur le serveur (`ai-jobs-k8s.calixteair.fr`), à côté de la prod Compose. Kind y a été préféré à une installation Kubernetes classique (k3s) : celle-ci aurait modifié le pare-feu du serveur et pris les ports 80/443 déjà utilisés. Avec Kind, tout Kubernetes reste dans un conteneur ; le reverse proxy existant envoie simplement le trafic vers le port 30851 de ce conteneur.

Un dossier `deploy/k8s/` adapte les manifests au serveur sans les dupliquer (kustomize) : vrais secrets lus dans le gestionnaire de secrets au lieu des valeurs pédagogiques, volume à chemin fixe inclus dans les sauvegardes du serveur, modèle Ollama du réseau privé. Le script `deploy.sh` crée le cluster s'il n'existe pas, charge les images, applique les manifests, relance les pods dont la configuration a changé et attend la fin du Job d'import.

[Figure 9 : `ai-jobs-k8s.calixteair.fr` ouvert dans le navigateur]

---

## 11. Difficultés (partie devops)

| Problème | Cause | Solution |
|---|---|---|
| L'application démarrait avant que la base soit prête | `depends_on` n'attend que le démarrage du conteneur | Healthcheck sur la base + `condition: service_healthy` |
| Nouveau schéma jamais appliqué sur le serveur | MySQL n'exécute ses scripts d'init que sur un volume vide | Empreinte des scripts et des données, scripts rejoués quand elle change (§8.1) |
| Failles critiques signalées par Trivy dans l'image MySQL | Outils inutiles embarqués (MySQL Shell, `gosu`) | Suppression de ces outils, conteneur lancé directement sous `mysql` |
| Deux builds de CI simultanés se marchaient dessus | Même nom de projet Compose et mêmes ports | Nom de projet et ports dérivés du numéro d'exécuteur Jenkins |
| Dashboard bloqué sur « Please wait… » en ligne | Streamlit utilise des WebSockets, non relayés par défaut par le reverse proxy | Activation du support WebSocket sur le proxy |
| MySQL mal démarré sous Kubernetes | Variable `MYSQL_PORT=tcp://…` injectée par Kubernetes pour le Service `mysql` | `enableServiceLinks: false` |
| Requêtes en échec à la suppression d'un pod `app` | Le pod s'arrêtait avant que Kubernetes ait fini de le retirer du Service | Délai de 5 s avant l'arrêt (`preStop`) |
| Base incomplète après le premier `make k8s-up` | Les pods étaient relancés pendant l'import initial | Relance seulement si le déploiement existait déjà |
| Kind ne pouvait pas créer son réseau sur le serveur | Toutes les plages d'adresses automatiques de Docker étaient déjà prises | Réseau créé par le script avec une plage fixe libre |
| MySQL tué à l'arrêt du serveur (code 137) | `docker stop` n'attend que 10 secondes, le nœud en demande environ 90 | Délai d'arrêt porté à 120 secondes |
| Nouveau modèle non pris par la gateway Kubernetes | Les pods ne lisent leur configuration qu'au démarrage | Empreinte de la configuration posée sur les pods : ils sont relancés quand elle change |
| Merge par le bouton GitHub non déployé | Commit signé par GitHub, refusé par la règle de signature | Comportement voulu ; un commit signé par le responsable devops relance le déploiement |

---

## 12. Conclusion (partie devops) — pistes d'amélioration

- Automatiser le test T6 (filtres) et la reconstruction T8 dans la CI (issue #45).
- Déployer la prod Kubernetes automatiquement au même moment que la prod Compose, au lieu du `deploy.sh` manuel.
- Alléger l'image de l'application (674 Mo, surtout pandas et plotly).

---

## Annexes (partie devops)

Commandes utilisées :

```bash
# Compose
cp .env.example .env && docker compose up --build
docker compose ps
docker compose down          # données conservées
docker compose down -v       # données supprimées
make smoke                   # T1 à T5
make test-persistence        # T7

# Kubernetes
make k8s-up
make k8s-test                # étapes 8 à 11 (Job d'import, résilience, persistance)
make k8s-import              # relance le Job d'import
kubectl get nodes
kubectl get pods,services,pvc -n ai-jobs
kubectl describe pod <pod> -n ai-jobs
kubectl logs <pod> -n ai-jobs
kubectl delete pod <pod-app> -n ai-jobs      # résilience
kubectl delete pod <pod-mysql> -n ai-jobs    # persistance
make k8s-down
```
