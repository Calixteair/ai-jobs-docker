# Contribuer au projet

## Mise en place

Prérequis : Git, Docker (avec Compose v2), Python 3.12+, `make`.

```bash
git clone https://github.com/Calixteair/ai-jobs-docker.git
cd ai-jobs-docker
make venv      # environnement Python de dev dans .venv
make hooks     # (optionnel) vérifications automatiques avant chaque commit
make env       # crée .env depuis .env.example
make help      # liste toutes les commandes
```

## Organisation

- Le travail est suivi sur le [GitHub Project](https://github.com/users/Calixteair/projects/3) : une carte = une issue.
- Avant de commencer une issue : l'assigner à soi et la passer en **In progress**.
- Une issue est prête (*Definition of Ready*) quand son objectif et ses critères d'acceptation sont clairs et qu'elle n'est bloquée par rien.

## Branches

```
feature/<n°>-<slug> ──PR──► dev (staging) ──PR de release──► main (production)
```

| Branche | Usage |
|---|---|
| `main` | Production. Uniquement via une PR depuis `dev`. |
| `dev` | Intégration, branche par défaut. Uniquement via PR. |
| `feature/<n°>-<slug>` | Une issue = une branche, créée depuis `dev` à jour. |
| `fix/<n°>-<slug>` | Correctif. |
| `docs/<n°>-<slug>` | Documentation / rapport. |

```bash
git switch dev && git pull
git switch -c feature/27-filtres-dashboard
```

## Commits

Format [Conventional Commits](https://www.conventionalcommits.org/fr/) :

```
<type>(<portée optionnelle>): <résumé à l'impératif, en minuscules>

<détail optionnel : pourquoi, pas comment>

Closes #27
```

Types : `feat`, `fix`, `docs`, `test`, `ci`, `chore`, `refactor`.
Exemples : `feat(app): filtres pays et secteur`, `fix(db): healthcheck en TCP`.

## Pull requests

1. `make lint test` passe en local.
2. PR vers `dev`, description remplie (le modèle s'affiche automatiquement), `Closes #<n°>`.
3. Carte en **In review**. Une fois la CI verte, le **bot de review** (`calixteair-reviewer`) relit la PR en quelques minutes avec un modèle de langage et poste sa review :
   - **approuvée** : le bot merge lui-même dans `dev` (commit signé), puis le staging est redéployé ;
   - **changements demandés** : corriger et pousser, le bot relit le nouveau commit ;
   - **commentaire sans merge** : la PR touche un chemin de `.github/CODEOWNERS` (`Jenkinsfile`, `Makefile`, `deploy/`, `scripts/`, `compose*.yaml`, `.github/`), ou le diff est trop long : review de Calixteair obligatoire. Le code data (nettoyage, exploration) va dans `pipeline/`, pas dans `scripts/`, réservé aux scripts lancés par la CI.
4. Personne ne merge dans `dev` à la main : seul un commit signé par le bot ou par Calixteair part en staging. Une relecture entre membres reste bienvenue (commentaires, questions) avant que le bot passe.

### CI : Jenkins

La CI tourne sur [jenkins.calixteair.fr](https://jenkins.calixteair.fr) (connexion Keycloak avec le compte fourni par l'équipe DevOps), deux dossiers :

- **PR des projets de groupe → Calixteair → ai-jobs-docker** : un job par PR (tests seulement, sans aucun accès de déploiement) ;
- **Projets de groupe → Calixteair → ai-jobs-docker** : les branches `dev` (images + staging), `main` (images) et les tags `vX.Y.Z` signés par Calixteair (prod).

- Étapes : lint (ruff), tests unitaires avec couverture du code (échec sous 90 %), tests d'intégration MySQL + T7, smoke tests T1–T5, scan de secrets (gitleaks) ; reconstruction T8 en plus sur `dev`, `main` et les tags. Mêmes commandes qu'en local : `make lint test test-int test-persistence smoke test-rebuild`.
- Le statut remonte sur la PR (`continuous-integration/jenkins/pr-merge`) : il est **obligatoire** pour merger dans `dev` et `main`. Le lien *Details* ouvre le build (logs, rapports de tests).
- Relancer un build : bouton **Build Now** sur le job de la branche ou de la PR (membres du groupe uniquement).

Relire une PR, c'est : comprendre le changement, lancer les commandes de test, vérifier l'absence de secret et poser des questions plutôt que deviner.

## Definition of Done

- Code mergé dans `dev` via une PR relue, CI verte.
- Tests ajoutés, ou absence justifiée dans la PR.
- Documentation à jour si le comportement change.
- Preuve dans `rapport/preuves/` si la tâche sert un test T1–T8 du sujet.

## Scripts de la base

Les `*.sql` de `database/scripts_initialisation/` sont rejoués au démarrage de la base dès qu'ils changent, y compris sur le staging et la prod déjà créés ([VPS_SETUP §3.2](docs/VPS_SETUP.md#32-réinitialisation-des-données)). Ils doivent donc être **rejouables** : `DROP TABLE IF EXISTS` puis `CREATE`, insertion complète, et suppression d'une table renommée.

## Secrets

Jamais de mot de passe, token ou clé dans le dépôt (il est public) : uniquement dans `.env`, qui est ignoré par Git. La CI (Jenkins) lance `gitleaks` sur tout l'historique.
