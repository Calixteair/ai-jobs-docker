# Commandes communes du projet — utilisées en local et par la CI.
# `make help` pour la liste.

VENV   ?= .venv
PYTHON := $(VENV)/bin/python
PIP    := $(VENV)/bin/pip

COMPOSE      := docker compose
COMPOSE_TEST := $(COMPOSE) -f compose.yaml -f compose.test.yaml

# Bonus Kubernetes (cluster Kind local, manifests dans k8s/)
KIND_CLUSTER := ai-jobs
K8S_IMAGES   := ai-jobs-app:local ai-jobs-db:local ai-jobs-gateway:local
KUBECTL      := kubectl --context kind-$(KIND_CLUSTER)

.DEFAULT_GOAL := help
.PHONY: help venv hooks lint format test env up down ps logs smoke test-ia db-up db-down db-reset db-shell db-logs test-persistence test-rebuild test-int k8s-up k8s-status k8s-import k8s-test k8s-down

help: ## Affiche cette aide
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "} {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

$(VENV)/.installed: requirements-dev.txt
	python3 -m venv $(VENV)
	$(PIP) install --quiet --upgrade pip
	$(PIP) install --quiet -r requirements-dev.txt
	touch $@

venv: $(VENV)/.installed ## Crée l'environnement virtuel de dev

hooks: venv ## Installe les hooks pre-commit (ruff, fichiers, clés privées)
	$(VENV)/bin/pre-commit install

lint: venv ## Vérifie le style (ruff)
	$(VENV)/bin/ruff check .
	$(VENV)/bin/ruff format --check .

format: venv ## Formate le code (ruff)
	$(VENV)/bin/ruff check --fix .
	$(VENV)/bin/ruff format .

test: venv ## Lance les tests unitaires, avec la couverture du code (seuil dans pyproject.toml)
	$(VENV)/bin/pytest tests/unit --junitxml=report.xml --cov --cov-report=term --cov-report=xml:coverage.xml

test-int: venv db-up ## Lance les tests d'intégration contre MySQL (démarre la base)
	$(VENV)/bin/pytest tests/integration -m integration --junitxml=report-integration.xml

# --------------------------------------------------------------------------- #
# Base de données
# --------------------------------------------------------------------------- #

.env:
	cp .env.example .env
	@echo ".env créé depuis .env.example (valeurs factices)"

env: .env ## Crée .env depuis .env.example s'il n'existe pas

up: .env ## Construit et démarre toute la stack (app sur http://localhost:8501)
	$(COMPOSE) up -d --build --wait

down: ## Arrête la stack (les données sont conservées)
	$(COMPOSE) down

ps: ## État des conteneurs
	$(COMPOSE) ps

logs: ## Logs de la stack
	$(COMPOSE) logs -f

smoke: .env ## Tests T1 à T5 + IA indisponible (stack complète sans Ollama, depuis zéro), puis down -v
	./scripts/smoke.sh

test-ia: .env ## Test IA de bout en bout : gateway + Ollama (qwen2.5:0.5b, gardé en cache), une génération
	./scripts/test_ia.sh

db-up: .env ## Construit et démarre MySQL (port 127.0.0.1:3307 pour les tests)
	$(COMPOSE_TEST) up -d --build --wait db

db-down: ## Arrête la base (les données sont conservées)
	$(COMPOSE_TEST) down

db-reset: ## Supprime la base ET son volume (réinitialisation complète au prochain db-up)
	$(COMPOSE_TEST) down -v

db-shell: .env ## Ouvre un client MySQL dans le conteneur
	$(COMPOSE) exec db sh -c 'mysql -u"$$MYSQL_USER" -p"$$MYSQL_PASSWORD" "$$MYSQL_DATABASE"'

db-logs: ## Affiche les logs de la base
	$(COMPOSE) logs -f db

test-persistence: .env ## Test T7 : les données survivent à down/up
	./scripts/test_persistance.sh

test-rebuild: .env ## Test T8 : supprime conteneurs, volumes et images, reconstruit sans cache, vérifie les 1 500 offres
	./scripts/test_reconstruction.sh

# Pods déjà là : ils gardent l'ancienne image :local, on les relance pour prendre la nouvelle.
# Pas au premier lancement : relancer MySQL pendant son initialisation la laisserait incomplète.
# Le Job d'import terminé est supprimé avant l'apply : il est recréé, donc rejoué (sans effet sur une
# base complète), et une nouvelle image ne heurte pas son modèle de pod immuable.
k8s-up: .env ## Bonus K8s : crée le cluster Kind, y charge les images et applique k8s/ (http://localhost:30851)
	kind get clusters | grep -qx $(KIND_CLUSTER) || kind create cluster --config k8s/kind-config.yaml
	$(COMPOSE) build app db gateway
	kind load docker-image --name $(KIND_CLUSTER) $(K8S_IMAGES)
	if $(KUBECTL) -n ai-jobs get deployment mysql >/dev/null 2>&1; then \
	  $(KUBECTL) -n ai-jobs delete job mysql-import --ignore-not-found && \
	  $(KUBECTL) apply -k k8s/ && $(KUBECTL) -n ai-jobs rollout restart deployment; \
	else \
	  $(KUBECTL) apply -k k8s/; \
	fi
	$(KUBECTL) -n ai-jobs rollout status deployment --timeout=300s
	$(KUBECTL) -n ai-jobs wait --for=condition=complete job/mysql-import --timeout=300s

k8s-status: ## Bonus K8s : état des ressources du namespace ai-jobs
	$(KUBECTL) -n ai-jobs get deployments,jobs,pods,services,pvc,networkpolicies -o wide

k8s-import: ## Bonus K8s : relance le Job d'import (sans effet si la base est complète) et affiche ses logs
	$(KUBECTL) -n ai-jobs delete job mysql-import --ignore-not-found
	$(KUBECTL) apply -f k8s/import-job.yaml
	$(KUBECTL) -n ai-jobs wait --for=condition=complete job/mysql-import --timeout=300s
	$(KUBECTL) -n ai-jobs logs job/mysql-import

k8s-test: ## Bonus K8s : résilience (pod app), persistance (pod MySQL) et rejeu du Job d'import
	./scripts/k8s-resilience.sh

k8s-down: ## Bonus K8s : supprime le cluster Kind (et donc ses données)
	kind delete cluster --name $(KIND_CLUSTER)
