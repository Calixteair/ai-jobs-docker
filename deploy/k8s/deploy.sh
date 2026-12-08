#!/bin/bash
# Déploie la seconde prod (Kubernetes) sur le VPS, en root : deploy/k8s/deploy.sh <version>
#   <version> = v1.1.0 (images vX.Y.Z-<préfixe> d'une release) ou sha-<commit> (images <préfixe>-sha-<commit>).
# Crée le cluster Kind s'il n'existe pas, charge les images Harbor dans le nœud (pas d'identifiants
# de registre dans le cluster), crée les Secrets depuis OpenBao, applique l'overlay puis attend la fin
# du Job d'import des données.
set -euo pipefail

CLUSTER=ai-jobs-k8s
NODE=$CLUSTER-control-plane
CTX=kind-$CLUSTER
NS=ai-jobs
REGISTRY=registry.calixteair.fr/ai-jobs/ai-jobs
ENV_FILE=/run/ai-jobs/.env
# Hors des réseaux Docker du VPS (172.17-31.x, 192.168.x), du tailnet et des plages internes du
# cluster (pods 10.244.0.0/16, services 10.96.0.0/12)
NODE_SUBNET=172.16.10.0/24
DATA_DIR=/home/calixteair/docker/projects/ai-jobs-k8s/data
HERE=$(cd "$(dirname "$0")" && pwd)
KUBECTL=(kubectl --context "$CTX")

image() {  # $1 = préfixe (app, db, gateway) ; $2 = version
  case $2 in
    v*) echo "$REGISTRY:$2-$1" ;;
    *) echo "$REGISTRY:$1-$2" ;;
  esac
}

ensure_network() {
  # Réseau du nœud créé ici avec un sous-réseau fixe : les plages automatiques de Docker sont toutes
  # prises par les stacks du VPS (kind échoue alors avec « address pools fully subnetted »).
  docker network inspect "$CLUSTER" >/dev/null 2>&1 && return
  docker network create -d bridge --subnet "$NODE_SUBNET" --ipv6 --subnet fc00:f853:ccd:e794::/64 \
    -o com.docker.network.bridge.enable_ip_masquerade=true -o com.docker.network.driver.mtu=1500 \
    "$CLUSTER" >/dev/null
}

ensure_data_dir() {
  # Données MySQL (PV mysql-data-vps) : dossier de l'utilisateur mysql de l'image (uid 999), fermé aux autres (le gid 999 de l'hôte est un autre groupe)
  install -d -m 700 -o root -g root "$DATA_DIR"
  install -d -m 700 -o 999 -g 0 "$DATA_DIR/mysql"
}

ensure_cluster() {
  ensure_data_dir
  ensure_network
  # Pas de grep -q : il fermerait le tube avant la fin de kind (échec avec pipefail)
  if ! kind get clusters 2>/dev/null | grep -x "$CLUSTER" >/dev/null; then
    mkdir -p /var/lib/ai-jobs-k8s/containerd
    KIND_EXPERIMENTAL_DOCKER_NETWORK=$CLUSTER kind create cluster --config "$HERE/kind-config.yaml"
  fi
  # Joint par NPM sous le nom du nœud (nodePort 30851), sans port publié sur l'hôte
  docker network connect nginx-reverse-proxy "$NODE" 2>/dev/null || true
}

load_images() {  # $1 = version
  local p img
  for p in app db gateway; do
    img=$(image "$p" "$1")
    docker pull -q "$img" >/dev/null
    kind load docker-image --name "$CLUSTER" "$img"
  done
}

env_value() {  # $1 = variable de $ENV_FILE (vide si absente)
  sed -n "s/^$1=//p" "$ENV_FILE" | tail -1
}

apply_secrets() {
  [[ -s $ENV_FILE ]] || { echo "$ENV_FILE absent : bao-agent@ai-jobs tourne-t-il ?" >&2; exit 1; }
  [[ $(env_value MYSQL_DATABASE) == ai_jobs ]] || { echo "MYSQL_DATABASE ≠ ai_jobs (ConfigMap)" >&2; exit 1; }
  "${KUBECTL[@]}" apply -f "$HERE/../../k8s/namespace.yaml"
  # Valeurs passées par fichiers (jamais en argument de commande, visibles dans ps)
  "${KUBECTL[@]}" -n "$NS" create secret generic ai-jobs-db --dry-run=client -o yaml \
    --from-env-file=<(grep -E '^MYSQL_(USER|PASSWORD|ROOT_PASSWORD)=' "$ENV_FILE") \
    | "${KUBECTL[@]}" apply -f -
  "${KUBECTL[@]}" -n "$NS" create secret generic ai-jobs-llm --dry-run=client -o yaml \
    --from-env-file=<(echo "OPENROUTER_API_KEY=$(env_value OPENROUTER_API_KEY)") \
    | "${KUBECTL[@]}" apply -f -
}

config_hash() {  # $@ = objets lus par un Deployment (configmap/x, secret/y) : empreinte de leurs données
  local o
  for o; do "${KUBECTL[@]}" -n "$NS" get "$o" -o jsonpath='{.data}'; done | sha256sum | cut -c1-16
}

restart_on_config_change() {
  # Les pods ne relisent ConfigMap et Secrets qu'au démarrage : l'empreinte de ce qu'ils lisent, posée
  # sur leur modèle de pod, les relance quand elle change (et seulement alors). MySQL exclu : ses
  # variables ne servent qu'à initialiser une base vide.
  local d
  for d in "app configmap/ai-jobs-config secret/ai-jobs-db" "gateway configmap/ai-jobs-config secret/ai-jobs-llm"; do
    set -- $d
    "${KUBECTL[@]}" -n "$NS" patch deployment "$1" -p \
      "{\"spec\":{\"template\":{\"metadata\":{\"annotations\":{\"ai-jobs/config-hash\":\"$(config_hash "${@:2}")\"}}}}}"
  done
}

apply_manifests() {  # $1 = version
  # Kustomization temporaire à côté de ce dossier : kustomize refuse les chemins absolus et un
  # dossier parent (cycle)
  local tmp; tmp=$(mktemp -d "$HERE/../.k8s-version.XXXXXX")
  cat > "$tmp/kustomization.yaml" <<YAML
resources:
  - ../k8s
images:
  - {name: ai-jobs-app, newName: ${REGISTRY}, newTag: $(image app "$1" | cut -d: -f2)}
  - {name: ai-jobs-db, newName: ${REGISTRY}, newTag: $(image db "$1" | cut -d: -f2)}
  - {name: ai-jobs-gateway, newName: ${REGISTRY}, newTag: $(image gateway "$1" | cut -d: -f2)}
YAML
  # Job d'import terminé : supprimé puis recréé avec l'image de cette version (son modèle de pod est
  # immuable). Rejoué à chaque déploiement, sans effet sur une base déjà complète.
  "${KUBECTL[@]}" -n "$NS" delete job mysql-import --ignore-not-found
  "${KUBECTL[@]}" apply -k "$tmp"
  rm -rf "$tmp"
  restart_on_config_change
  "${KUBECTL[@]}" -n "$NS" rollout status deployment --timeout=300s
  wait_import
}

wait_import() {
  # Échec de l'import = déploiement en échec, avec les logs du Job
  if ! "${KUBECTL[@]}" -n "$NS" wait --for=condition=complete job/mysql-import --timeout=600s; then
    "${KUBECTL[@]}" -n "$NS" logs job/mysql-import --tail=50 >&2 || true
    echo "Job mysql-import en échec" >&2
    exit 1
  fi
  "${KUBECTL[@]}" -n "$NS" logs job/mysql-import
}

main() {
  [[ ${1:-} =~ ^(v[0-9]+\.[0-9]+\.[0-9]+|sha-[0-9a-f]{40})$ ]] \
    || { echo "usage : $0 vX.Y.Z | sha-<commit complet>" >&2; exit 2; }
  ensure_cluster
  load_images "$1"
  apply_secrets
  apply_manifests "$1"
}

main "$@"
