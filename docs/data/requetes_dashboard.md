# Requêtes SQL du dashboard

Requêtes brutes qui alimenteront les graphiques du dashboard (issue #18), écrites et validées avant le code de l'application : `app/queries.py` les reprendra en y ajoutant les filtres (#25, #26). Les tables interrogées sont décrites dans [schema_base.md](schema_base.md), leur chargement dans [import_base.md](import_base.md).

## 1. Les requêtes

Une requête par fichier dans [`database/requetes/`](../../database/requetes/), chacune commentée (ce qu'elle calcule, pour quel graphique). Ce dossier n'est pas copié dans l'image de la base : les requêtes ne s'exécutent pas au démarrage.

| Fichier | Question | Graphique visé | Technique SQL |
|---|---|---|---|
| `01_salaire_par_metier.sql` | Quels métiers paient le mieux ? | Barres horizontales (25 métiers) | `GROUP BY`, médiane par fonctions de fenêtre |
| `02_salaire_par_pays.sql` | Où les salaires sont-ils les plus élevés ? | Barres ou carte (14 pays) | `GROUP BY`, médiane par fonctions de fenêtre |
| `03_repartition_teletravail.sql` | Quelle part d'offres en présentiel, hybride, à distance ? | Camembert | `SUM(COUNT(*)) OVER ()` pour le total |
| `04_top_competences.sql` | Quelles compétences sont les plus demandées ? | Barres horizontales (top 15) | Jointure `job_skills` → `skills` |
| `05_salaire_par_experience.sql` | Combien rapporte l'expérience ? | Barres ou courbe (4 niveaux) | Tri par `experience_rank`, médiane |

Toutes sont des `SELECT` en lecture seule, exécutables avec l'utilisateur applicatif (le dashboard n'écrit jamais dans la base).

Pour les lancer à la main sur la base démarrée :

```bash
make db-up
docker compose exec -T db sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -t' < database/requetes/01_salaire_par_metier.sql
```

## 2. Médiane : calculée en SQL, par fonctions de fenêtre

MySQL n'a ni `MEDIAN()` ni `PERCENTILE_CONT()`. Deux possibilités : la calculer en SQL avec des fonctions de fenêtre (MySQL 8+), ou rapatrier tous les salaires et la calculer en Python (`pandas.Series.median`).

**Méthode retenue (SQL)**, détaillée dans `01_salaire_par_metier.sql` :

1. Dans une CTE (`WITH classement AS (...)`), `ROW_NUMBER() OVER (PARTITION BY groupe ORDER BY salaire)` donne le rang de chaque salaire dans son groupe, `COUNT(*) OVER (PARTITION BY groupe)` l'effectif `n` du groupe.
2. La médiane est la moyenne des salaires de rang `FLOOR((n+1)/2)` et `CEIL((n+1)/2)` : le salaire du milieu si `n` est impair (les deux rangs sont égaux), la moyenne des deux salaires du milieu si `n` est pair. C'est la définition de pandas.
3. `AVG(CASE WHEN rang IN (...) THEN salaire END)` : le `CASE` vaut `NULL` hors du milieu et `AVG` ignore les `NULL`. Moyenne, médiane, min et max sortent du même `GROUP BY`.

**Pourquoi en SQL plutôt qu'en Python :**

- **Seuls les résultats sortent de la base** : 25 lignes pour les métiers au lieu de 1 500 salaires, et cela reste vrai si le dataset grossit.
- **Une requête par graphique** : quand les filtres du dashboard arriveront (#25, #26), un seul `WHERE` s'appliquera à la moyenne comme à la médiane, sans risque de calculer l'une sur des données filtrées et l'autre non.
- **Même définition que pandas**, ce qui permet de la vérifier (§3).

**Inconvénients assumés** : la requête est plus longue qu'un simple `AVG`, et les fonctions de fenêtre demandent MySQL 8 ou plus (le projet utilise 8.4).

## 3. Validation : résultats recoupés avec pandas

Chaque requête est exécutée telle quelle dans la base par `tests/integration/test_requetes_db.py` (lancé par la CI via `make test-int`), et son résultat est comparé au même calcul fait par pandas sur les tables du nettoyage :

- groupes identiques, effectifs, minimums et maximums identiques ;
- moyennes et médianes à 0,5 près (seul écart possible : l'arrondi, MySQL arrondit les « ,5 » vers le haut et Python au pair) ; pourcentages à 0,05 point près ;
- tri attendu (salaire décroissant, ou niveaux d'expérience de Entry à Lead).

Les médianes sont identiques à pandas sur les 43 groupes (25 métiers, 14 pays, 4 niveaux), dont 23 à effectif pair : les deux cas de la formule sont couverts. Un test qui fausse la formule de la médiane échoue bien.

`tests/unit/test_requetes_sql.py` vérifie en plus, sans base, qu'il y a au moins 5 requêtes, chacune en lecture seule (une seule instruction `SELECT` ou `WITH`) et commentée.

## 4. Résultats

Salaires annuels en dollars US, sur les 1 500 offres (2025 et janvier à mars 2026).

### Salaire par métier

| Métier | Offres | Moyen | Médian | Min | Max |
|---|---:|---:|---:|---:|---:|
| AI Solutions Architect | 52 | 251 577 | 238 000 | 180 000 | 384 000 |
| Senior ML Engineer | 64 | 247 953 | 227 000 | 180 000 | 374 400 |
| LLM Engineer | 75 | 240 960 | 232 000 | 160 000 | 360 000 |
| AI Agent Developer | 57 | 225 649 | 209 000 | 155 000 | 348 000 |
| Multimodal AI Engineer | 67 | 221 791 | 209 000 | 160 000 | 360 000 |
| RAG Engineer | 53 | 218 226 | 215 000 | 145 000 | 336 000 |
| NLP Engineer | 55 | 210 855 | 180 000 | 145 000 | 348 000 |
| Computer Vision Engineer | 46 | 209 174 | 201 000 | 145 000 | 336 000 |
| Generative AI Engineer | 71 | 206 761 | 177 000 | 150 000 | 354 000 |
| Deep Learning Engineer | 58 | 203 810 | 193 500 | 141 000 | 324 000 |
| AI Infrastructure Eng | 55 | 203 527 | 196 000 | 140 000 | 324 000 |
| ML Engineer | 55 | 202 582 | 194 000 | 120 000 | 336 000 |
| AI Security Engineer | 50 | 200 400 | 194 500 | 140 000 | 312 000 |
| MLOps Engineer | 51 | 199 216 | 189 000 | 130 000 | 312 000 |
| AI Product Manager | 70 | 194 571 | 185 000 | 140 000 | 312 000 |
| AI Research Scientist | 50 | 192 280 | 183 000 | 115 000 | 336 000 |
| Senior Data Scientist | 66 | 188 333 | 164 000 | 157 000 | 261 600 |
| Data Engineer (AI) | 51 | 176 157 | 160 000 | 130 000 | 264 000 |
| Data Scientist | 61 | 173 639 | 159 000 | 138 000 | 234 000 |
| Robotics Engineer (AI) | 74 | 170 851 | 151 500 | 125 000 | 288 000 |
| AI Engineer | 64 | 159 859 | 140 500 | 100 000 | 296 000 |
| AI Compliance Manager | 66 | 155 939 | 146 500 | 100 000 | 240 000 |
| Prompt Engineer | 71 | 151 451 | 144 000 | 90 000 | 240 000 |
| AI Ethics Officer | 56 | 148 482 | 134 000 | 110 000 | 252 000 |
| AI Business Analyst | 62 | 134 145 | 116 000 | 95 000 | 216 000 |

Les métiers d'architecture et d'ingénierie des modèles (AI Solutions Architect, Senior ML Engineer, LLM Engineer) dépassent 240 000 $ en moyenne, près du double des métiers d'analyse et de gouvernance (AI Business Analyst, AI Ethics Officer). La médiane est sous la moyenne pour tous les métiers : quelques salaires très élevés tirent la moyenne vers le haut (écarts les plus forts : NLP Engineer et Generative AI Engineer, environ 30 000 $).

### Salaire par pays

| Pays | Offres | Moyen | Médian |
|---|---:|---:|---:|
| USA | 515 | 226 190 | 219 000 |
| Global | 82 | 222 044 | 221 000 |
| UAE | 62 | 194 226 | 186 500 |
| Switzerland | 76 | 190 592 | 167 500 |
| Australia | 78 | 188 000 | 180 500 |
| France | 66 | 183 152 | 160 000 |
| Singapore | 71 | 181 831 | 180 000 |
| Germany | 81 | 181 180 | 173 000 |
| UK | 90 | 180 644 | 167 500 |
| Canada | 85 | 180 588 | 159 000 |
| Netherlands | 74 | 175 257 | 160 000 |
| Japan | 76 | 170 132 | 158 500 |
| China | 87 | 134 287 | 140 000 |
| India | 57 | 133 123 | 140 000 |

Les États-Unis concentrent un tiers des offres (515) et les salaires les plus hauts. « Global » (offres sans pays de rattachement, décision K6) arrive juste derrière, avec la médiane la plus haute : ces offres sans pays se rémunèrent au niveau américain. La Chine et l'Inde ferment la marche autour de 133 000 $ de moyenne ; ce sont les deux seuls pays où la médiane dépasse la moyenne (peu de très hauts salaires).

### Répartition du télétravail

| Mode de travail | Offres | Part | Salaire moyen |
|---|---:|---:|---:|
| Hybrid | 686 | 45,7 % | 192 694 |
| Fully Remote | 445 | 29,7 % | 197 967 |
| On-site | 369 | 24,6 % | 195 269 |

Les trois quarts des offres permettent au moins une part de télétravail. Le mode de travail ne change presque pas le salaire moyen (moins de 3 % d'écart) : il n'y a pas de « prime » ni de « décote » du télétravail dans ce dataset.

### Compétences les plus demandées

| Compétence | Offres | Part des offres |
|---|---:|---:|
| Python | 942 | 62,8 % |
| SQL | 422 | 28,1 % |
| Cloud | 402 | 26,8 % |
| Communication | 365 | 24,3 % |
| Leadership | 363 | 24,2 % |
| Research | 363 | 24,2 % |
| Statistics | 341 | 22,7 % |
| Agile | 340 | 22,7 % |
| Linux | 320 | 21,3 % |
| Problem Solving | 314 | 20,9 % |
| PyTorch | 302 | 20,1 % |
| Git | 295 | 19,7 % |
| Fine-tuning | 164 | 10,9 % |
| LLMs | 125 | 8,3 % |
| Kubernetes | 123 | 8,2 % |

Python est demandé dans près de deux offres sur trois, plus de deux fois plus que la compétence suivante (SQL). Les compétences transverses (communication, leadership, résolution de problèmes) pèsent autant que les outils techniques. Les compétences propres à l'IA générative (Fine-tuning, LLMs) restent minoritaires, autour de 10 %.

### Salaire par expérience

| Niveau | Offres | Moyen | Médian | Min | Max |
|---|---:|---:|---:|---:|---:|
| Entry (0-2 yrs) | 385 | 150 039 | 145 000 | 90 000 | 300 000 |
| Mid (3-5 yrs) | 370 | 175 984 | 162 000 | 94 000 | 354 000 |
| Senior (6-9 yrs) | 364 | 214 280 | 208 000 | 95 000 | 374 400 |
| Lead (10+ yrs) | 381 | 240 055 | 238 000 | 90 000 | 384 000 |

Le salaire moyen progresse à chaque niveau, de 150 000 $ (Entry) à 240 000 $ (Lead), soit +60 %. Les quatre niveaux ont des effectifs proches (364 à 385 offres), ce qui rend la comparaison équilibrée. Les fourchettes se recouvrent largement : le minimum reste autour de 90 000 $ à tous les niveaux, le métier et le pays comptent donc autant que l'expérience.

### Précautions de lecture

- 288 offres ont un salaire au-dessus de leur propre fourchette (`salary_above_range`, décision K1) ; elles sont conservées et pèsent sur les moyennes. C'est une raison de plus de montrer la médiane.
- 2026 ne couvre que janvier à mars : ces requêtes agrègent toute la période, sans comparaison d'une année sur l'autre.
- Les montants sont ceux du dataset, en dollars, sans correction du coût de la vie entre pays.
