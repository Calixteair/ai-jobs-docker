# Rapport — partie App (brouillon)

> Brouillon des sections du rapport qui relèvent de la zone app : application Streamlit (§6) et dashboard (§9),
> avec la part applicative des tests (§10), des difficultés (§11) et de la conclusion (§12).
> Même format et même numérotation (trame du sujet, §15) que `brouillon_devops.md`, qui contient déjà la
> section 8 (Docker Compose) : elle n'est pas répétée ici. Les chiffres cités sont ceux de la base sans filtre,
> relus dans MySQL le 7 décembre 2026. Les emplacements `[Figure A…]` sont les captures à insérer ; leur
> numérotation sera fondue avec celle des autres parties dans le PDF.

---

## 6. Application Streamlit

### 6.1 Organisation du code

L'application tient dans le dossier `app/` : six modules Python, environ 1 600 lignes. Chaque module a une seule responsabilité, et un seul connaît Streamlit.

| Module | Rôle | Ce qu'il ne fait pas |
|---|---|---|
| `app.py` | Interface : page, barre latérale, cache, messages d'erreur | Aucun SQL, aucun calcul |
| `db.py` | Connexion à MySQL : configuration, moteur, attente de la base, test de vie | Aucune requête métier |
| `queries.py` | Onze requêtes SQL, chacune une fonction `(connexion, filtres) → tableau` | Aucun affichage, aucun arrondi |
| `charts.py` | Sept graphiques, chacun une fonction `tableau → figure Plotly` | Aucun accès à la base |
| `analyses.py` | Texte d'interprétation des deux analyses, seuils, limites affichées | Aucun accès à la base |
| `formatting.py` | Nombres écrits à la française (`194 892 $`, `+8,6 %`, `mars 2026`) | — |
| `llm.py` | Appel à la gateway IA : configuration, streaming, délai maximal, erreurs lisibles | Aucun affichage, aucun prompt |
| `assistant.py` | Contexte envoyé au modèle (extrait borné des résultats) et messages ; prompt système dans `prompts/` | Aucun accès à la base ni au réseau |

Le trajet d'une donnée est toujours le même :

```
filtres choisis ──► app.py ──► cache ──► queries.py ──► MySQL (WHERE, GROUP BY)
                                                            │
        page ◄── charts.py (figure) / analyses.py (texte) ◄── tableau de résultats
```

Raisons de ce découpage :
- **Tout se teste sans navigateur.** `db.py`, `queries.py`, `charts.py`, `analyses.py` et `formatting.py` n'importent pas Streamlit : chacun est testé seul (§10).
- **Les calculs sont faits par MySQL**, pas par l'application : filtres (`WHERE`), agrégations (`GROUP BY`), médianes. pandas ne sert qu'à transporter le résultat jusqu'au graphique. L'application ne lit jamais le CSV et n'envoie que des `SELECT`.
- **Un changement reste local** : modifier une requête ne touche pas l'affichage, changer un graphique ne touche pas le SQL.

Les dépendances se limitent à six paquets aux versions épinglées (`requirements.txt`) : Streamlit, pandas, Plotly, SQLAlchemy, PyMySQL et cryptography (exigé par PyMySQL pour l'authentification de MySQL 8).

### 6.2 Connexion à la base

| Élément | Choix | Pourquoi |
|---|---|---|
| Paramètres | Variables d'environnement `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, remplies par Compose à partir du `.env` | Aucun paramètre en dur dans le code. Si l'une des trois dernières manque, la page le dit en la nommant |
| Hôte | `db`, le nom du service Compose (valeur par défaut) | Résolu par le DNS du réseau Docker ; jamais d'adresse IP |
| Pilote | SQLAlchemy + PyMySQL | PyMySQL est écrit en Python : rien à compiler dans l'image `slim`. L'URL est construite par SQLAlchemy, qui échappe les caractères spéciaux du mot de passe |
| Attente au démarrage | `SELECT 1` répété, 5 tentatives espacées de 2 secondes | Filet de sécurité en plus du healthcheck de Compose (§8) : l'application peut démarrer pendant un redémarrage de MySQL |
| Connexions coupées | `pool_pre_ping`, délai de connexion de 5 secondes | Une connexion coupée par un redémarrage de MySQL est détectée et remplacée avant d'être utilisée |
| Moteur partagé | Un seul moteur de connexion pour toute l'application (`st.cache_resource`) | Streamlit réexécute tout le script à chaque clic : sans cela, chaque clic rouvrirait une connexion |
| Mot de passe | Jamais affiché, jamais journalisé | La barre latérale affiche l'hôte, le port et le nom de la base ; les logs, `utilisateur@hôte:port/base`. Les erreurs journalisées sont celles du pilote, sans la requête ni ses paramètres |

### 6.3 Requêtes et filtres

Les six filtres de la page forment un objet `Filters`, non modifiable. Chaque requête reçoit la même clause `WHERE`, construite par une seule fonction : les filtres se combinent par `AND` (une offre doit les respecter tous), les valeurs d'un même filtre par `IN` (l'une ou l'autre).

```sql
SELECT remote_work AS mode_travail, COUNT(*) AS nb_offres, …
FROM jobs
WHERE country IN :countries AND experience_level IN :experience_levels   -- paramètres liés
GROUP BY remote_work
```

- **Pas d'injection SQL possible** : les valeurs choisies ne sont jamais collées dans le texte de la requête par l'application. Elles passent en paramètres liés, échappés par le pilote. Seuls des noms de colonnes d'une liste fermée, écrite dans le code, entrent dans le SQL.
- **Médiane** : MySQL n'a pas de fonction `MEDIAN()`. Elle est calculée par fonctions de fenêtre (`ROW_NUMBER()` classe les salaires, `COUNT(*) OVER ()` donne leur nombre, on garde le ou les rangs du milieu). Ces fonctions s'appliquent après le `WHERE` : la médiane suit donc les filtres.
- **Listes des filtres** : les valeurs proposées sont lues dans la base, jamais écrites dans le code.

### 6.4 Cache des résultats

Les données sont importées une seule fois, à l'initialisation de la base, et l'application ne fait que lire : un résultat reste juste longtemps. Chaque résultat de requête est donc gardé en mémoire (`st.cache_data`).

| Réglage | Valeur | Pourquoi |
|---|---|---|
| Clé | Nom de la requête + filtres (valeurs triées) + seuil ou limite éventuels | Deux sélections identiques donnent le même résultat, quel que soit l'ordre des clics |
| Durée de vie | 10 minutes | Garde-fou : si la base est réimportée sans redémarrer l'application, un ancien résultat disparaît au plus tard dix minutes après. Assez long pour une démonstration où l'on revient sur les mêmes filtres |
| Taille | 500 résultats au plus | Les filtres se combinent : le nombre de sélections possibles est très grand, la mémoire est bornée |
| Après une panne | Cache et connexion vidés | La base a pu être réinitialisée entre-temps : un résultat d'avant la panne ne doit pas être réaffiché |

Mesuré dans les logs du conteneur (`rapport/preuves/T6_filtres.txt`) : le premier affichage envoie 11 requêtes à MySQL, de 3 à 18 ms chacune. Un changement de filtre en envoie 9 (la liste des filtres et la présentation ne dépendent pas des filtres). Un retour sur une sélection déjà vue n'en envoie aucune :

```
13:59:29,975 INFO app : Requête kpis exécutée en 8 ms
…
13:59:30,130 INFO app : Page affichée : 66 offre(s), filtres : {'Pays': ['France']}
13:59:59,156 INFO app : Page affichée : 1500 offre(s), filtres : aucun        ← aucune requête : cache
```

### 6.5 Gestion des erreurs et journaux

L'utilisateur ne voit jamais de trace d'erreur brute. Chaque situation a son message :

| Situation | Ce que la page affiche |
|---|---|
| Variable d'environnement manquante | « Configuration incomplète », avec le nom de la variable et un renvoi à `.env.example` |
| Base injoignable au démarrage (après les 5 tentatives) | « Base de données injoignable », les commandes à lancer (`docker compose ps`, `docker compose logs db`) et un bouton « Réessayer » |
| Base arrêtée pendant l'utilisation | Le même message. La page le détecte à chaque affichage (un `SELECT 1`) : sans ce contrôle, elle afficherait encore « Base connectée » et d'anciens résultats venus du cache |
| Tables absentes ou requête en échec | « Lecture des données impossible » et le bouton « Réessayer » |
| Aucune offre pour les filtres choisis | Un avertissement ; les indicateurs affichent « — » plutôt qu'un zéro trompeur, et les graphiques ne sont pas tracés |

L'état de la connexion est visible en permanence en haut de la barre latérale : « Base connectée — MySQL 8.4.13 » ou « Base non connectée », jamais les deux. Essai réel : `docker compose stop db` fait apparaître le message ; `docker compose start db` puis « Réessayer » rend la page.

[Figure A1 : message « Base de données injoignable » après `docker compose stop db`]

Les journaux sortent sur la sortie standard (`docker compose logs app`) : la connexion, une ligne par requête réellement envoyée à MySQL avec sa durée, et une ligne par page affichée avec les filtres actifs.

---

## 9. Dashboard

### 9.1 Structure de la page

Le dashboard est une seule page, lue de haut en bas : présentation, indicateurs clés, cinq visualisations, deux analyses originales. La barre latérale porte l'état de la connexion, les six filtres et le bouton de réinitialisation.

[Figure A2 : vue d'ensemble du dashboard sans filtre (présentation, état de la connexion, indicateurs clés)]

**Page d'accueil.** Trois blocs ouvrent la page : le **contexte** (ce que l'application analyse), la **source** (le dataset du sujet, nettoyé puis importé dans MySQL) et les **limites du dataset** (§9.6). Les chiffres de la présentation sont lus dans la base : 1 500 offres publiées de janvier 2025 à mars 2026, 25 métiers, 14 pays (« Global » compris) et 93 compétences.

### 9.2 Filtres

| Filtre | Colonne de `jobs` | Valeurs |
|---|---|---|
| Pays | `country` | 14 |
| Niveau d'expérience | `experience_level` | 4, de Entry à Lead |
| Secteur | `industry` | 12 |
| Mode de travail | `remote_work` | 3 |
| Catégorie de métier | `job_category` | 12 |
| Métier | `job_title` | 25 |

- Un filtre laissé vide ne restreint rien ; plusieurs valeurs d'un même filtre s'ajoutent ; les filtres se combinent entre eux.
- **Toute la page suit les filtres** : indicateurs, graphiques, analyses et leur texte d'interprétation. Seule la présentation décrit toujours le dataset entier.
- Les six colonnes filtrées sont indexées dans la base (§4).

Essai dans l'application réelle (test T6, `rapport/preuves/T6_filtres.txt`), contre-vérifié par les mêmes sélections en SQL direct :

| Étape | Offres | Salaire moyen | Salaire médian | Score de demande |
|---|---|---|---|---|
| Aucun filtre | 1 500 | 194 892 $ | 180 000 $ | 87,5 / 100 |
| Pays = France | 66 | 183 152 $ | 160 000 $ | 88,2 / 100 |
| + Niveau = Senior (6-9 yrs) | 7 | 192 571 $ | 193 000 $ | 90,1 / 100 |
| Réinitialisation | 1 500 | 194 892 $ | 180 000 $ | 87,5 / 100 |

[Figure A3 : dashboard filtré sur Pays = France, indicateurs et graphiques recalculés]

### 9.3 Indicateurs clés

| Indicateur | Calcul (MySQL, sur les offres filtrées) | Sans filtre |
|---|---|---|
| Offres | `COUNT(*)` | 1 500 |
| Salaire annuel moyen | `AVG(annual_salary_usd)` | 194 892 $ |
| Salaire annuel médian | Fonctions de fenêtre (§6.3) | 180 000 $ |
| Score de demande moyen | `AVG(demand_score)` | 87,5 / 100 |

La moyenne dépasse la médiane de 14 892 $ : quelques salaires élevés la tirent vers le haut. C'est la raison d'afficher les deux.

### 9.4 Visualisations

Chaque graphique porte comme titre la question à laquelle il répond.

| # | Question | Forme | Lecture, sans filtre |
|---|---|---|---|
| 1 | Quels métiers paient le plus ? | Barres horizontales classées, 25 métiers | AI Solutions Architect en tête (251 577 $), AI Business Analyst en bas (134 145 $) |
| 2 | Où les salaires sont-ils les plus élevés ? | Barres horizontales classées, 14 pays | USA (226 190 $, 515 offres) puis « Global » (222 044 $) ; China et India ferment la marche (134 287 $ et 133 123 $) |
| 3 | Sur site, hybride ou à distance ? | Une barre de 100 % en trois segments | Hybrid 45,7 %, Fully Remote 29,7 %, On-site 24,6 % |
| 4 | Quelles compétences sont les plus demandées ? | Barres horizontales, les 15 premières | Python dans 62,8 % des offres, loin devant SQL (28,1 %) et Cloud (26,8 %) |
| 5 | Combien l'expérience rapporte-t-elle ? | Colonnes groupées, moyenne et médiane, 4 niveaux | De 150 039 $ (Entry) à 240 055 $ (Lead), soit +60 % |

[Figure A4 : les cinq visualisations sans filtre]

Choix de présentation :
- **Barres horizontales** pour les classements : les libellés longs (métiers, compétences) se lisent sans être penchés ni coupés.
- **Une barre de 100 % plutôt qu'un camembert** pour les modes de travail : trois parts se comparent mieux sur une même ligne que par des angles.
- **Moyenne et médiane côte à côte** par niveau d'expérience : leur écart montre si quelques salaires élevés tirent la moyenne.
- **Couleurs** : palette lisible par les daltoniens, avec un jeu de teintes par thème (clair, sombre). Une couleur suit ce qu'elle désigne : un mode de travail garde la sienne quand un filtre en retire un autre.
- **Rien n'est lisible seulement au survol** : l'infobulle donne le détail (médiane, minimum, maximum, nombre d'offres), et un tableau repliable « Voir les données » donne les mêmes valeurs sous chaque graphique.
- **Un seul axe de valeurs** par graphique, et pas de zoom : sur des barres, il n'apporte rien et se déclenche par erreur.

### 9.5 Analyses originales

Deux questions que les cinq graphiques ne tranchent pas. Chaque analyse est présentée de la même façon : un graphique, puis quatre blocs séparés, **Données**, **Traitement**, **Interprétation** (encadrée) et **À lire avec prudence**. Le lecteur sait toujours si une phrase vient des données, d'un calcul ou d'une conclusion. Le texte d'interprétation est écrit à partir du résultat de la requête : il suit les filtres, et dit quand une comparaison n'est plus possible.

**Analyse 1 — Les rôles LLM sont-ils mieux payés que les autres ?**

- *Données* : colonne `is_llm_role`, qui marque cinq métiers (LLM Engineer, Generative AI Engineer, Prompt Engineer, AI Agent Developer, RAG Engineer), soit 327 offres sur 1 500.
- *Traitement* : salaire moyen et prime IA moyenne par type de rôle, puis par niveau d'expérience ; écart = (rôles LLM − autres rôles) / autres rôles.
- *Résultat* : 207 746 $ contre 191 309 $, soit **+8,6 %**. À niveau d'expérience égal, l'écart existe à chaque niveau mais varie beaucoup : +1,2 % (Entry), +9,3 % (Mid), +11,8 % (Senior), +9,9 % (Lead). La prime IA va dans l'autre sens : 9,0 % pour les rôles LLM contre 11,4 % pour les autres.
- *Interprétation* : dans ce dataset, l'avantage des rôles LLM est presque nul en début de carrière, puis tourne autour de 10 % à partir du niveau Mid. Le dataset ne dit pas comment la prime IA est calculée, ni si elle est comprise dans le salaire : un salaire plus élevé avec une prime plus faible n'est pas forcément contradictoire.

[Figure A5 : analyse n°1, graphique et zone d'interprétation]

**Analyse 2 — Quelles compétences vont avec les meilleurs salaires ?**

- *Données* : table de liaison `job_skills` (9 428 lignes, environ six compétences par offre), jointe aux offres filtrées.
- *Traitement* : salaire moyen des offres qui demandent la compétence, comparé au salaire moyen de toutes les offres ; écart en %. Seules les compétences demandées par au moins une offre sur trente (et jamais moins de dix offres) sont gardées : une moyenne sur quelques offres ne dit rien. Sans filtre, le seuil est de 50 offres et il reste 52 compétences sur 93. Le graphique trace les huit écarts les plus hauts et les huit plus bas, de part et d'autre de zéro ; le tableau les donne tous.
- *Résultat* : System Design (+27,7 %), Prompt Engineering (+26,4 %) et RAG (+23,8 %) en tête ; Business Analysis (−31,1 %) en bas.
- *Interprétation* : une compétence signale surtout un métier, et on ne peut pas en déduire qu'elle augmente un salaire. L'exemple le plus net : la compétence Prompt Engineering n'est demandée que par des offres de LLM Engineer (55 offres, 246 382 $ en moyenne), troisième métier le mieux payé, alors que le métier Prompt Engineer est parmi les trois moins bien payés (151 451 $).

[Figure A6 : analyse n°2, graphique et zone d'interprétation]

Avec un filtre étroit, le texte change de sens ou s'efface de lui-même. Sur les 7 offres « France + Senior », l'analyse 1 annonce un écart de −13,0 % (les rôles LLM sont moins bien payés) et l'analyse 2 indique qu'il n'y a rien à comparer : moins de deux compétences atteignent dix offres.

### 9.6 Limites affichées

La page ne laisse pas croire que ses résultats décrivent le marché réel. Les limites, établies lors de la préparation (§5), sont affichées dès l'accueil et rappelées sous les analyses :

| Limite affichée | Conséquence pour la lecture |
|---|---|
| Dataset pédagogique, vraisemblablement généré : les salaires sont plafonnés à 1,2 fois le maximum de la fourchette du métier | Les résultats décrivent ce jeu de données, pas le marché réel |
| 58,4 % des offres datent de janvier à mars 2026 | Comparer 2025 et 2026 en nombre d'offres n'aurait pas de sens : aucun graphique ne le fait |
| Les années d'expérience n'ont aucun lien avec `experience_level` | Seul `experience_level` sert aux calculs |
| 82 offres sans pays, regroupées sous « Global » | « Global » est affiché à part et signalé : ce n'est pas un pays |
| Un filtre étroit laisse peu d'offres par groupe | L'effectif de chaque groupe figure dans le tableau de données |

Les trois chiffres cités (1,2 ; 58,4 % ; 82) sont recalculés sur la base par un test d'intégration, lancé par la CI à chaque PR : si le dataset change, le test échoue au lieu de laisser une phrase fausse sur la page.

### 9.7 Assistant IA

L'IA est présente à plusieurs endroits de la page, toujours sur un clic. En bas de page, une zone « Assistant IA » propose de **résumer la sélection** (indicateurs, graphiques et analyses pour les filtres actifs) et de **poser une question** libre sur ces résultats. Dans le reste de la page, de petites fonctions portent chacune sur une partie précise des données (voir « Fonctions intégrées » ci-dessous). Cette section décrit la partie application ; la gateway, l'emplacement du modèle et le choix de `qwen2.5` sont dans la partie devops (Extension 2).

**Trajet d'une demande.**

```
clic ──► app.py ──► assistant.py : contexte = extrait des résultats déjà lus dans MySQL (cache)
                         │
                         ▼
                    llm.py ──► gateway:8000 /v1/chat/completions (mode choisi) ──► Ollama ou OpenRouter
                         │
page ◄── texte affiché au fil de l'eau (streaming), sans interprétation Markdown
```

| Élément | Choix | Pourquoi |
|---|---|---|
| Client | `llm.py`, sur le modèle de `db.py` : configuration par variables d'environnement (`LLM_GATEWAY_URL`, `AI_ENABLED`, `LLM_MODE`, `LLM_TIMEOUT`), une seule exception (`LlmError`) au message lisible | L'interface ne connaît ni l'API ni ses erreurs ; aucune trace d'erreur n'atteint la page |
| Contexte | Filtres actifs, quatre indicateurs, puis les premières lignes de chaque résultat (6 métiers, 6 pays, 8 compétences…), au plus 3 500 caractères | Les chiffres viennent de MySQL, comme ceux des graphiques ; le CSV n'est jamais lu. Un petit modèle local a une fenêtre de contexte courte |
| Prompt système | Fichier versionné `app/prompts/assistant_systeme.txt` (numéro de version en commentaire) | Il se relit et se modifie comme du code, et chaque changement passe en revue |
| Consignes au modèle | Français, texte simple, uniquement les données fournies, dire quand elles ne suffisent pas, signaler les groupes de moins de 10 offres, pas de causalité, jamais de SQL ni de code | Limiter les réponses inventées et rappeler les limites du dataset (§9.6) |
| Déclenchement | Uniquement sur un clic ; la réponse est gardée tant que les filtres ne changent pas | Streamlit réexécute tout le script à chaque interaction : sans cela, chaque clic relancerait une génération de plusieurs secondes |
| Attente | Indicateur « L'assistant rédige sa réponse… », texte affiché au fil de l'eau | La première phrase apparaît avant la fin de la génération |
| Mention | « Réponse générée par un modèle de langage, peut contenir des erreurs » au-dessus des boutons, et sous chaque réponse « via Ollama (modèle) », « via OpenRouter (modèle) » ou, en mode auto, « via OpenRouter — secours, Ollama indisponible » | Le modèle peut être local ou distant, et l'utilisateur doit savoir lequel a répondu |
| Choix du backend | Dans la barre latérale : « Ollama, secours OpenRouter » (défaut, ou `LLM_MODE`), « Ollama seul », « OpenRouter seul », avec l'état des deux backends (`GET /v1/backends`, gardé 10 s) | L'utilisateur décide si ses demandes peuvent sortir vers un service distant ; un mode indisponible est annoncé avant le clic |

**Fonctions intégrées.** Chacune a son propre contexte, plus court que celui du résumé, et sa réponse est gardée dans `st.session_state` tant que les filtres et le mode ne changent pas.

| Fonction | Où | Contexte envoyé | Réponse attendue |
|---|---|---|---|
| Expliquer ce graphique | Sous chacun des 5 graphiques et des 2 analyses | Filtres actifs + le seul tableau du graphique (mêmes extraits que le résumé) | 2 à 4 phrases : ce qu'il montre, le point marquant, une précaution |
| Ce qu'il faut retenir | Sous les indicateurs clés | Filtres actifs + 4 indicateurs | 3 puces |
| Comparer au marché entier | Sous les indicateurs, quand un filtre est actif | Indicateurs de la sélection + indicateurs sans filtre (une requête `kpis` de plus, en cache) | 1 ou 2 phrases |
| Filtrer en langage naturel | Barre latérale, au-dessus des filtres | Valeurs possibles de chaque filtre (lues dans la base) + la demande, 200 caractères au plus | Un JSON `{filtre: [valeurs]}`, validé avant d'être appliqué |

**Sécurité.**
- **Pas de SQL généré.** Le modèle ne reçoit que des résultats déjà calculés ; sa réponse est seulement affichée, jamais exécutée. Un test vérifie qu'une réponse contenant `DROP TABLE jobs` n'envoie aucune requête à la base.
- **Contexte borné.** 3 500 caractères pour les données, 500 pour la question, 60 par libellé ; la gateway plafonne en plus la longueur des réponses.
- **Injection de consignes (prompt injection).** Les libellés du dataset et la question sont des données : retours à la ligne, caractères de contrôle et chevrons retirés, puis placés entre balises `<donnees>` et `<question>` que le prompt système désigne comme des données, jamais des instructions. Cela réduit le risque sans l'annuler : un modèle de langage peut toujours suivre une consigne glissée dans une question. L'impact reste limité, car le modèle n'a accès à rien d'autre que ce contexte, ne déclenche aucune action et ne voit aucun secret (la clé OpenRouter reste dans la gateway).
- **Affichage.** La réponse est affichée telle quelle : ni lien, ni image, ni HTML, ni formule interprétés. Une image glissée dans une réponse ne peut donc pas faire charger une adresse externe par le navigateur.
- **Filtre en langage naturel : liste blanche.** C'est la seule réponse du modèle qui a un effet. Elle n'est jamais exécutée : `assistant.parse_filters` lit le premier objet JSON, ne garde que les six clés connues et, pour chaque valeur, l'option de la base qui lui correspond (même texte sans tenir compte de la casse, ou nom court comme « Senior » pour « Senior (6-9 yrs) »). Une valeur absente de la base, une clé inconnue ou un JSON invalide sont jetés ; ce qui reste est une sélection que l'utilisateur aurait pu faire à la main. Les valeurs cochées passent ensuite, comme toutes les autres, en paramètres liés dans `queries.py`. Prompt séparé et versionné : `app/prompts/filtre_systeme.txt`.
- **Coût d'OpenRouter.** La production est publique : la gateway limite les requêtes OpenRouter à `OPENROUTER_RPM` par minute (10 par défaut), secours compris, et répond 429 au-delà. Le dashboard affiche alors « Trop de requêtes envoyées à OpenRouter : réessayez dans une minute ou choisissez Ollama ».

**Dégradation.** Avec `AI_ENABLED=false`, la zone affiche « Assistant IA désactivé », aucun bouton IA n'apparaît et aucune requête ne part (pas même l'état des backends). Gateway absente, 503 (aucun modèle joignable) ou délai dépassé : un message clair à la place de la réponse, le reste de la page est intact (testé avec `AppTest` pour chacun de ces cas).

**Limites.**
- **Hallucinations** : le modèle peut mal recopier un chiffre ou tirer une conclusion que les données ne permettent pas, surtout le petit modèle local (`qwen2.5:0.5b`, choisi pour tourner sur le processeur de n'importe quel poste). D'où la mention et le renvoi aux tableaux de la page.
- **Latence**, mesurée le 8 décembre 2026 sur la stack locale (`qwen2.5:0.5b`, conteneur Ollama limité à 2 cœurs, sans carte graphique, données sans filtre) : premier résumé 73 s (chargement du modèle compris), résumés suivants 17 à 41 s, question courte 4 à 7 s. Quand le contexte n'a pas encore été lu par le modèle, le premier mot met jusqu'à ~30 s à apparaître (lecture des ~1 200 jetons du contexte sur processeur), puis le texte s'écrit au fil de l'eau. Sur le VPS, `qwen2.5:7b` tourne sur une carte graphique (partie devops, E2.3).
- **Qualité du petit modèle local** : sur les mêmes données, `qwen2.5:0.5b` a d'abord répété la même phrase en boucle dans ses résumés ; la température est passée de 0,2 à 0,5 et la réponse limitée à 350 jetons, ce qui coupe court à une boucle. Il reste peu fiable : à la question « quel métier paie le mieux ? », il a répondu juste une fois (AI Solutions Architect, 251 577 $) et faux une autre (LLM Engineer). Ce modèle sert à rendre la stack autonome chez le correcteur, pas à produire des analyses ; la mention d'erreur possible n'est pas décorative.
- **Contexte partiel** : le modèle ne voit qu'un extrait ; une question sur un métier absent des six premiers reçoit « les données ne permettent pas de répondre ».
- **Pas de mémoire** : chaque question repart du contexte de la page, sans les échanges précédents.
- **Filtre en langage naturel avec le petit modèle** : essayé le 9 décembre 2026 sur la stack locale avec « Je cherche des postes seniors en France en télétravail », `qwen2.5:0.5b` a répondu en 3 s et posé Pays = France et Métier = Senior Data Scientist, Senior ML Engineer : il a pris « seniors » pour des intitulés de métier et ignoré le télétravail. Les valeurs posées étaient valides (liste blanche) et affichées, donc faciles à corriger ; un modèle plus gros traduit mieux. Temps mesurés sur la même stack : « Ce qu'il faut retenir » 4 s, « Expliquer ce graphique » 8 à 10 s, « Comparer au marché entier » 4 à 5 s.

---

## 10. Tests (partie app)

Les commandes et la CI sont décrites dans la partie devops ; cette section précise ce que les tests de l'application vérifient.

| Niveau | Outil | Tests | Ce qui est vérifié |
|---|---|---|---|
| Unitaire | pytest ; SQLite en mémoire pour les requêtes | 126 | Construction de la clause `WHERE`, paramètres liés, formes des résultats, figures Plotly (ordre, couleurs, valeurs), phrases d'interprétation, formats de nombres, configuration et attente de la base |
| Interface | `streamlit.testing.v1.AppTest` | 36 | La page s'exécute sans navigateur : filtres → indicateurs, graphiques et analyses recalculés ; messages d'erreur et bouton « Réessayer » ; cache (aucune requête au second affichage) ; montants en dollars affichés tels quels |
| Assistant IA | pytest, gateway remplacée par un faux transport HTTP (`httpx.MockTransport`) ; `AppTest` | 40 + 16 | Configuration, streaming, 503, délai dépassé, gateway absente (y compris une vraie connexion refusée), flux illisible ; contexte construit depuis les résultats et borné, libellés et question nettoyés ; dans la page : aucune génération sans clic, IA désactivée sans requête, erreurs affichées sans casser le reste, réponse affichée sans interprétation Markdown, aucune requête SQL envoyée par la génération |
| Intégration | pytest contre un vrai MySQL en conteneur | 98 | Chaque requête est comparée au même calcul refait en pandas sur les données nettoyées, sans filtre et avec des filtres combinés : deux calculs indépendants doivent donner le même nombre |

Correspondance avec les tests du sujet :
- **T5 (connexion)** : état « Base connectée — MySQL 8.4.13 » lu sur la page ; tests d'intégration exécutés par le moteur de `db.py`, comme dans l'application.
- **T6 (filtres)** : tests d'interface à chaque PR, et essai dans l'application réelle (`rapport/preuves/T6_filtres.txt`, tableau du §9.2).

---

## 11. Difficultés (partie app)

| Problème | Cause | Solution |
|---|---|---|
| Montants affichés sans leur « $ », avec le texte entre deux montants déformé | Streamlit lit ce qui est entre deux « $ » comme une formule mathématique | Tout le texte de la page passe par une fonction qui protège le « $ » ; test de non-régression |
| Pas de médiane en SQL | MySQL n'a pas de fonction `MEDIAN()` | Fonctions de fenêtre (§6.3), vérifiées contre pandas |
| Moyennes légèrement différentes de celles de pandas (86,9698 au lieu de 86,969827…) | Sur des entiers, `AVG()` de MySQL renvoie un décimal arrondi à 4 décimales | Conversion en `DOUBLE` avant la moyenne |
| Page affichant encore « Base connectée » et d'anciens résultats après l'arrêt de MySQL | La connexion et les résultats sont gardés d'un affichage à l'autre | `SELECT 1` à chaque affichage ; connexion et cache vidés dès que la base ne répond plus |
| Mêmes filtres, requêtes relancées | L'ordre des clics changeait la clé de cache (« USA puis France » ≠ « France puis USA ») | Valeurs triées avant de former la clé |
| Indicateurs tronqués sur un écran étroit (« 194 8… ») | Quatre colonnes de largeur égale | Rangée qui passe à la ligne : chaque indicateur garde sa largeur |
| Tests d'interface qui s'influençaient entre eux | Le cache de Streamlit est commun à tout le processus de test | Caches vidés avant chaque test |

---

## 12. Conclusion (partie app) — pistes d'amélioration

- **Assistant IA** : garder l'historique d'une conversation (aujourd'hui, chaque question repart du seul contexte de la page), et mesurer la qualité des réponses sur un jeu de questions de référence.
- **Utilisateur MySQL en lecture seule** pour l'application : elle n'envoie que des `SELECT`, mais son compte a aujourd'hui tous les droits sur la base.
- **Analyse dans le temps** à partir de `posting_period`, en proportions et non en nombre d'offres, à cause du déséquilibre entre 2025 et 2026 (§9.6).
- **Tests dans un vrai navigateur** (thème sombre, écran étroit), aujourd'hui vérifiés à la main.

---

## Annexes (partie app)

Commandes utilisées :

```bash
make up                        # toute la stack ; dashboard sur http://localhost:8501
docker compose logs -f app     # connexion, requêtes envoyées et leur durée, pages affichées
make test                      # tests unitaires et d'interface (sans Docker)
make test-int                  # requêtes comparées à pandas sur un vrai MySQL
docker compose stop db         # essai du message « Base de données injoignable »
docker compose start db        # puis bouton « Réessayer »
```
