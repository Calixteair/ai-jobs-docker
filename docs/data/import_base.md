# Import des données dans MySQL

Chargement automatique des tables `jobs`, `skills` et `job_skills` au démarrage de la base (issue #17). Le schéma des tables est décrit dans [schema_base.md](schema_base.md).

## 1. Chaîne complète

```mermaid
flowchart LR
    A[data/ai_jobs_market_2025_2026.csv<br/>CSV brut, versionné] -->|pipeline/cleaning.py<br/>au build de l'image| B[jobs.csv, skills.csv, job_skills.csv<br/>/var/lib/mysql-files/]
    B -->|02_import.sql<br/>LOAD DATA INFILE| C[(MySQL<br/>jobs, skills, job_skills)]
    D[01_schema.sql<br/>création des tables] --> C
```

| Étape | Où | Ce qui se passe |
|---|---|---|
| Nettoyage | `database/Dockerfile`, étape `cleaning` | `pipeline/cleaning.py` produit les 3 CSV à partir du CSV brut. Même script et même version de pandas qu'en local et en CI. Une anomalie non prévue fait échouer le build. Python et pandas ne restent pas dans l'image finale. |
| Copie | `database/Dockerfile`, étape finale | Les CSV sont copiés dans `/var/lib/mysql-files/`, seul dossier autorisé pour `LOAD DATA INFILE` par l'image officielle (`secure-file-priv`). |
| Création des tables | `01_schema.sql` | `DROP TABLE IF EXISTS` puis `CREATE TABLE` (voir [schema_base.md](schema_base.md)). |
| Import | `02_import.sql` | Vide les tables puis charge `jobs`, `skills`, et `job_skills` en dernier (clés étrangères). |
| Empreinte des données | `03_empreinte_donnees.sql`, généré au build | Commentaires seuls : l'empreinte SHA-256 des 3 CSV (voir §3). |

Les CSV nettoyés ne sont pas versionnés (`data/processed/` est ignoré par Git) : l'image les régénère à chaque build, elle est donc autonome (CI, staging, prod, Kubernetes).

## 2. Garanties de l'import

- **Mode strict de MySQL 8** : une valeur invalide (hors `ENUM`, texte dans une colonne numérique, `CHECK` violé, clé en double ou orpheline) arrête l'import avec une erreur, au lieu d'être tronquée ou ignorée. La base reste alors « unhealthy » et l'application ne démarre pas sur des données fausses.
- **Résultat attendu** : 1 500 offres, 93 compétences, 9 428 liaisons, 0 avertissement, 0 ligne ignorée.
- **Rejouable** : chaque script peut être relancé, même seul (`02_import.sql` vide les tables avant de les remplir).

Vérifié par `tests/integration/test_import_db.py` (lancé par la CI via `make test-int`) : volumes, liaisons sans doublon ni orpheline, contenu identique ligne à ligne au nettoyage pandas, agrégats MySQL = agrégats pandas, empreinte cohérente avec les CSV de l'image.

## 3. Limite : l'initialisation ne tourne que sur un volume vide

L'image officielle MySQL n'exécute les scripts de `/docker-entrypoint-initdb.d` qu'**au premier démarrage, quand le volume de données est vide**. Sur un volume déjà rempli, ils sont ignorés : sans autre mécanisme, une base existante garderait l'ancien schéma et les anciennes données.

Ce que fait le projet pour lever cette limite :

- **En local** : `make db-reset` supprime la base et son volume, le `make db-up` suivant réinitialise tout (schéma + import).
- **Volume existant (staging, prod)** : `database/bin/schema-sync.sh` (#107) rejoue tous les scripts `*.sql` au démarrage quand leur empreinte a changé depuis la dernière application (table `_schema_sync`). D'où l'obligation pour 01 et 02 d'être rejouables.
- **Kubernetes** : le Job `mysql-import` (`k8s/import-job.yaml`, `database/bin/import.sh`) rejoue `schema-sync.sh` depuis l'image de la base, contre le Service `mysql`, puis compare le nombre de lignes de chaque table à celui des CSV et force le rejeu s'ils diffèrent (base vidée ou abîmée).
- **Données modifiées sans script modifié** : `schema-sync.sh` ne regarde que les `*.sql`. Le fichier `03_empreinte_donnees.sql`, généré au build, contient l'empreinte des CSV : si le nettoyage ou le dataset change, son contenu change, et l'import est rejoué. Si rien ne change, rien n'est rejoué au redémarrage.

Conséquence à connaître : un rejeu **recrée les tables et recharge tout**. C'est voulu ici, car la base n'est alimentée que par le dataset (aucune écriture par l'application) ; ce ne serait pas acceptable pour une base où les utilisateurs écrivent des données.

## 4. Commandes utiles

```bash
make db-up        # construit l'image (nettoyage compris) et démarre la base
make test-int     # tests d'intégration, dont l'import
make db-reset     # supprime la base et son volume : réimport complet au prochain db-up
```
