# AI Jobs Market 2025–2026 — Projet Docker 4A

Application Web d'analyse du marché de l'emploi IA : **Streamlit** + **MySQL**, orchestrés par **Docker Compose**.

> 🚧 En cours de développement — voir [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Documentation

- [Cadrage](docs/CADRAGE.md) — périmètre, choix techniques, organisation
- [Roadmap](docs/ROADMAP.md) — sprints et jalons

## Démarrage rapide

_À compléter (Sprint 2)._

```bash
cp .env.example .env
docker compose up --build
# http://localhost:8501
```

## Assistant IA (gateway LLM)

L'app n'appelle jamais un modèle directement : elle passe par le service `gateway`
(API compatible OpenAI, `POST http://gateway:8000/v1/chat/completions`), avec un **mode** dans `model` :

| Mode | Comportement |
|---|---|
| `auto` (défaut) | Ollama s'il est disponible, sinon OpenRouter |
| `ollama` | Ollama uniquement ; indisponible → 503, aucun traitement |
| `openrouter` | OpenRouter directement (nécessite `OPENROUTER_API_KEY`) |

- `GET /v1/backends` donne l'état des deux backends ; l'en-tête `X-LLM-Backend` indique qui a répondu.
- Seuls `messages`, `stream`, `temperature`, `top_p`, `max_tokens` et `stop` sont relayés ; `max_tokens` est plafonné à `LLM_MAX_TOKENS` (1024 par défaut).
- En local, `COMPOSE_PROFILES=ia` (dans `.env`) démarre un conteneur Ollama avec `qwen2.5:0.5b`.
  **Premier démarrage long** (~9 min mesurées : image Ollama de 5 Go + modèle de 400 Mo), puis tout reste en cache.
  Le modèle est téléchargé depuis le registre d'Ollama (`registry.ollama.ai`) : seul appel réseau sortant du profil.
- Sans IA : `COMPOSE_PROFILES=` dans `.env`. Le dashboard démarre normalement, la gateway répond 503.

## Kubernetes (bonus)

Même application sur un cluster **Kind** local (un nœud = un conteneur Docker), manifests dans [`k8s/`](k8s/) :

```bash
make k8s-up       # crée le cluster, construit et charge les images (kind load), applique k8s/
make k8s-status   # déploiements, pods, services, PVC, règles réseau du namespace ai-jobs
# http://localhost:30851
make k8s-down     # supprime le cluster et ses données
```

Prérequis : [`kind`](https://kind.sigs.k8s.io/) et `kubectl`. Les mêmes manifests tournent sur le VPS, à côté de la
prod Compose : https://ai-jobs-k8s.calixteair.fr ([`docs/VPS_SETUP.md` §3.4](docs/VPS_SETUP.md#34-seconde-prod-kubernetes-bonus)).

Correspondance avec Compose :

| Compose | Kubernetes (`k8s/`) |
|---|---|
| `.env` | ConfigMap `ai-jobs-config` + Secrets `ai-jobs-db`, `ai-jobs-llm` (valeurs pédagogiques) |
| service `db`, volume `mysql_data` | Deployment `mysql` (stratégie `Recreate`), PVC `mysql-data`, Service `mysql` |
| service `app`, port 8501 | Deployment `app` (2 répliques, sondes sur `/_stcore/health`), Service NodePort 30851 |
| service `gateway`, réseau `llm` | Deployment `gateway`, Service `gateway`, NetworkPolicy : seule l'app joint la gateway et la base |
| healthcheck `db-healthcheck` | `startupProbe` et `readinessProbe` de MySQL |

Les pods tournent sans root, sans privilèges supplémentaires ni jeton d'API Kubernetes.
Pas de pod Ollama dans le cluster : en local, l'assistant IA s'affiche indisponible (ou passe par
OpenRouter si une clé est mise dans le Secret `ai-jobs-llm`).

## Workflow Git

`feature/<issue>-<slug>` → PR vers `dev` (staging) → PR vers `main` (production). Détails dans le [cadrage §6](docs/CADRAGE.md#6-stratégie-git).
