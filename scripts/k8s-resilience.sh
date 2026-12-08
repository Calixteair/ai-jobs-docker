#!/usr/bin/env bash
# Bonus Kubernetes, étapes 8 à 11 (issues #51, #52), sur le cluster Kind local (make k8s-up) :
#   app    : un pod app supprimé est recréé par le Deployment, le dashboard répond pendant ce temps ;
#   mysql  : le pod MySQL supprimé est recréé, les données sont toujours là (PVC mysql-data) ;
#   import : le Job d'import relancé ne duplique rien, réimporte une base vidée, et la NetworkPolicy
#            ne laisse joindre MySQL qu'aux pods autorisés.
# Usage : scripts/k8s-resilience.sh [app] [mysql] [import]   (les trois par défaut, make k8s-test)
#
# Comme pour T7, compter les lignes ne suffit pas à prouver la persistance : une base perdue serait
# réimportée avec les mêmes volumes. On écrit donc un marqueur unique avant de supprimer le pod.
set -euo pipefail

CTX=kind-ai-jobs
NS=ai-jobs
HEALTH_URL=http://127.0.0.1:30851/_stcore/health
KUBECTL=(kubectl --context "$CTX" -n "$NS")
# Volumes attendus : offres / compétences / liaisons (docs/data/import_base.md)
EXPECTED=1500/93/9428

log() { echo "[K8s] $*"; }
fail() {
  echo "[K8s] ÉCHEC : $*" >&2
  exit 1
}

# Requête SQL dans le pod MySQL, en root : le mot de passe est lu dans le pod, jamais affiché ni
# passé en argument. Requête par l'entrée standard (aucune mise entre guillemets à gérer).
# shellcheck disable=SC2016  # variables développées dans le pod, pas ici
sql() {
  "${KUBECTL[@]}" exec -i deploy/mysql -c mysql -- sh -c \
    'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -h 127.0.0.1 -uroot -N "$MYSQL_DATABASE"' <<<"$1"
}

counts() {
  sql "SELECT CONCAT((SELECT COUNT(*) FROM jobs), '/', (SELECT COUNT(*) FROM skills), '/',
                     (SELECT COUNT(*) FROM job_skills))"
}

# Ce que lit le dashboard : nombre d'offres vu depuis un pod app, avec son propre code (app/db.py)
app_reads() {
  "${KUBECTL[@]}" exec deploy/app -c app -- python -c \
    'import db, sqlalchemy as sa; e, _ = db.connect(); print(e.connect().execute(sa.text("SELECT COUNT(*) FROM jobs")).scalar())' \
    2>/dev/null
}

pods() {  # $1 = valeur du label app.kubernetes.io/name
  "${KUBECTL[@]}" get pods -l "app.kubernetes.io/name=$1" -o wide
}

# shellcheck disable=SC2016  # $n est une variable du modèle Go, pas du shell
ready_pods() {  # $1 = label : noms des pods prêts, hors pods en cours de suppression
  "${KUBECTL[@]}" get pods -l "app.kubernetes.io/name=$1" -o go-template='{{range .items}}{{$n := .metadata.name}}{{if not .metadata.deletionTimestamp}}{{range .status.conditions}}{{if and (eq .type "Ready") (eq .status "True")}}{{$n}}{{end}}{{end}}{{end}}{{"\n"}}{{end}}' \
    2>/dev/null | sed '/^$/d' || true
}

wait_ready() {  # $1 = label, $2 = nombre de pods prêts attendu, $3 = pod qui ne doit plus en faire partie
  for _ in $(seq 1 180); do
    if [[ $(ready_pods "$1" | grep -vxc "$3" || true) -ge $2 ]]; then
      return 0
    fi
    sleep 1
  done
  fail "$1 : pas $2 pod(s) prêt(s) en 180 s"
}

# Sonde du dashboard (globales : le trap de sortie doit encore les voir)
probe=
probe_log=

stop_probe() {
  [[ -n $probe ]] && kill "$probe" 2>/dev/null
  wait "$probe" 2>/dev/null || true
  probe=
}

test_app() {
  local victims victim ok total start
  log "=== Étape 10 : résilience, suppression des pods app un par un"
  pods app
  # Les deux répliques tour à tour : avec sessionAffinity ClientIP, la sonde ne parle qu'à un pod,
  # qui fait donc forcément partie des supprimés
  victims=$(ready_pods app)
  [[ $(wc -w <<<"$victims") -ge 2 ]] || fail "moins de 2 pods app prêts"

  # Sonde : une requête toutes les 0,2 s sur le NodePort du dashboard, pendant toute l'opération
  probe_log=$(mktemp)
  while :; do
    echo "$(date +%T.%2N) $(curl -s -o /dev/null -w '%{http_code}' --max-time 2 "$HEALTH_URL" || true)" >>"$probe_log"
    sleep 0.2
  done &
  probe=$!
  trap 'stop_probe; rm -f "$probe_log"' EXIT
  sleep 2

  for victim in $victims; do
    start=$(date +%s)
    log "$(date +%T.%2N) suppression de $victim"
    "${KUBECTL[@]}" delete pod "$victim"
    wait_ready app 2 "$victim"
    log "2 pods app prêts de nouveau après $(($(date +%s) - start)) s"
    pods app
  done
  sleep 2
  stop_probe

  ok=$(grep -c ' 200$' "$probe_log" || true)
  total=$(wc -l <"$probe_log")
  log "sonde $HEALTH_URL : $ok réponse(s) 200 sur $total pendant l'opération"
  grep -v ' 200$' "$probe_log" | sed 's/^/[K8s]   échec à /' || true
  rm -f "$probe_log"
  trap - EXIT
  for victim in $victims; do
    if ready_pods app | grep -qx "$victim"; then
      fail "$victim toujours présent"
    fi
  done
  [[ $ok -eq $total ]] || fail "$((total - ok)) requête(s) en échec pendant la recréation"
  log "OK : pods recréés par le Deployment, dashboard disponible sans interruption"
}

test_mysql() {
  local old new marker before after found start
  log "=== Étape 11 : persistance, suppression du pod MySQL"
  "${KUBECTL[@]}" get pvc mysql-data
  pods mysql
  old=$(ready_pods mysql | head -1)
  [[ -n $old ]] || fail "aucun pod MySQL prêt"

  marker="k8s-$(date +%s)-$RANDOM"
  sql "CREATE TABLE IF NOT EXISTS k8s_persistence (marker VARCHAR(64));
       INSERT INTO k8s_persistence VALUES ('$marker');"
  before=$(counts)
  log "marqueur écrit : $marker ; volumes avant : $before"

  start=$(date +%s)
  log "suppression de $old"
  "${KUBECTL[@]}" delete pod "$old"
  wait_ready mysql 1 "$old"
  new=$(ready_pods mysql | head -1)
  log "nouveau pod $new prêt après $(($(date +%s) - start)) s"
  pods mysql

  found=$(sql "SELECT COUNT(*) FROM k8s_persistence WHERE marker = '$marker'")
  after=$(counts)
  sql "DROP TABLE k8s_persistence"
  "${KUBECTL[@]}" get pvc mysql-data
  # Volume retrouvé, pas réimporté : la synchro du nouveau pod n'a rien rejoué
  "${KUBECTL[@]}" logs "$new" | grep '^\[schema-sync\]' || true
  log "pod avant : $old / après : $new"
  log "marqueur retrouvé : $found ; volumes après : $after"
  log "offres lues par l'app (pod app → Service mysql) : $(app_reads)"
  [[ $old != "$new" && $found == 1 && $after == "$before" ]] || fail "données perdues"
  log "OK : nouveau pod, mêmes données (PVC mysql-data)"
}

rerun_job() {
  "${KUBECTL[@]}" delete job mysql-import --ignore-not-found
  kubectl --context "$CTX" apply -f k8s/import-job.yaml
  "${KUBECTL[@]}" wait --for=condition=complete job/mysql-import --timeout=300s
  "${KUBECTL[@]}" get job mysql-import
  "${KUBECTL[@]}" logs job/mysql-import
}

# Pod jetable (image de la base, sans root ni jeton) qui tente d'ouvrir une connexion TCP vers MySQL
mysql_reachable_from() {  # $1 = label app.kubernetes.io/name du pod de test
  "${KUBECTL[@]}" run "np-test-$1" --image=ai-jobs-db:local --image-pull-policy=IfNotPresent \
    --labels="app.kubernetes.io/name=$1" --restart=Never --rm -i --quiet \
    --overrides='{"spec":{"automountServiceAccountToken":false,"enableServiceLinks":false,"securityContext":{"runAsNonRoot":true,"runAsUser":999}}}' \
    --command -- bash -c 'if timeout 5 bash -c "</dev/tcp/mysql/3306" 2>/dev/null; then
      echo "mysql:3306 joignable"; else echo "mysql:3306 injoignable (connexion bloquée)"; fi' 2>&1 | tail -1
}

test_import() {
  local c allowed denied
  log "=== Étape 8 : Job d'import"
  c=$(counts)
  log "volumes en base : $c (attendu $EXPECTED)"
  [[ $c == "$EXPECTED" ]] || fail "base incomplète avant le test"

  log "--- rejeu sur une base complète"
  rerun_job
  c=$(counts)
  log "volumes après le rejeu : $c"
  [[ $c == "$EXPECTED" ]] || fail "le rejeu a changé les données"

  log "--- rejeu sur une base vidée (liaisons supprimées, 500 offres supprimées)"
  sql "DELETE FROM job_skills; DELETE FROM jobs WHERE job_id > 'AIJOB1000';"
  log "volumes avant le Job : $(counts)"
  rerun_job
  c=$(counts)
  log "volumes après le Job : $c"
  log "offres lues par l'app : $(app_reads)"
  [[ $c == "$EXPECTED" ]] || fail "base non réimportée"

  log "--- NetworkPolicy mysql-depuis-app-seulement"
  allowed=$(mysql_reachable_from mysql-import)
  denied=$(mysql_reachable_from intrus)
  log "pod de test avec le label du Job (mysql-import) : $allowed"
  log "pod de test sans label autorisé (intrus)        : $denied"
  [[ $allowed == *" joignable" && $denied == *injoignable* ]] || fail "NetworkPolicy non respectée"
  log "OK : Job idempotent (aucun doublon), base vidée réimportée"
}

main() {
  local step
  kubectl config get-contexts "$CTX" >/dev/null 2>&1 || fail "contexte $CTX absent : make k8s-up"
  [[ $# -gt 0 ]] || set -- app mysql import
  for step; do
    case $step in
      app) test_app ;;
      mysql) test_mysql ;;
      import) test_import ;;
      *) fail "étape inconnue : $step (app, mysql, import)" ;;
    esac
  done
}

main "$@"
