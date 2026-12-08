#!/usr/bin/env bash
# Test d'intégration IA : une vraie génération de bout en bout, app → gateway → Ollama.
#   I1 démarrage de la gateway et d'Ollama (profil « ia »), modèle téléchargé ou déjà en cache
#   I2 la gateway voit Ollama disponible (GET /v1/backends)
#   I3 génération en mode « ollama » : 200, en-tête X-LLM-Backend: ollama, texte non vide
#
# Seuls gateway et ollama sont lancés (ni app ni base) : aucun port publié, donc aucun conflit
# avec une autre stack ; les requêtes partent de l'intérieur du conteneur gateway.
# Aucune clé OpenRouter : la variable est vidée, même si .env en contient une.
# Le modèle reste dans le volume <projet>_ollama_models (down sans -v) : il sert de cache au
# run suivant. IA_RESET=1 supprime aussi ce volume.
# COMPOSE_PROJECT_NAME isole deux exécutions (défaut : ai-jobs-ia).
set -euo pipefail

export COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-ai-jobs-ia}"
export COMPOSE_PROFILES=ia
# Modèle minimal imposé : le test ne doit jamais télécharger le modèle d'un .env local
export OLLAMA_MODEL=qwen2.5:0.5b OLLAMA_URL= OPENROUTER_API_KEY=
COMPOSE=(docker compose)
started=$(date +%s)

step() { echo "[$1] $2"; }
fail() {
  echo "[$1] ÉCHEC : $2" >&2
  "${COMPOSE[@]}" logs --tail=50 gateway ollama >&2 || true
  exit 1
}
cleanup() {
  if [[ "${IA_RESET:-0}" == 1 ]]; then
    "${COMPOSE[@]}" down -v >/dev/null 2>&1 || true
  else
    "${COMPOSE[@]}" down >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

# Requête HTTP lancée dans le conteneur gateway (Python de l'image, sans outil en plus).
# Affiche le code, l'en-tête X-LLM-Backend et le corps, séparés par des tabulations.
# shellcheck disable=SC2016
gateway_call() {
  "${COMPOSE[@]}" exec -T gateway python -c '
import sys, urllib.error, urllib.request
path, body = sys.argv[1], sys.argv[2].encode() or None
req = urllib.request.Request("http://127.0.0.1:8000" + path, data=body,
                             headers={"Content-Type": "application/json"})
try:
    resp = urllib.request.urlopen(req, timeout=180)
except urllib.error.HTTPError as exc:
    resp = exc
print(resp.status, resp.headers.get("X-LLM-Backend", "-"),
      resp.read().decode().replace("\n", " "), sep="\t")
' "$1" "${2:-}"
}

step I1 "Démarrage de la gateway et d'Ollama (modèle $OLLAMA_MODEL)"
cached=$(docker volume ls -q --filter "name=^${COMPOSE_PROJECT_NAME}_ollama_models$")
echo "     cache du modèle : ${cached:-absent (premier run, téléchargement)}"
"${COMPOSE[@]}" up -d --build --wait --wait-timeout 900 gateway ollama || fail I1 "démarrage impossible"
echo "     prêt en $(($(date +%s) - started)) s"

step I2 "État des backends vu par la gateway"
IFS=$'\t' read -r code _ body < <(gateway_call /v1/backends)
[[ "$code" == 200 && "$body" == *'"available":true'* ]] || fail I2 "Ollama non disponible : $code $body"
echo "     $body"

step I3 "Génération en mode ollama"
request='{"model": "ollama", "max_tokens": 16, "temperature": 0,
          "messages": [{"role": "user", "content": "Réponds seulement : bonjour"}]}'
t0=$(date +%s)
IFS=$'\t' read -r code backend body < <(gateway_call /v1/chat/completions "$request")
[[ "$code" == 200 ]] || fail I3 "code $code : $body"
[[ "$backend" == ollama ]] || fail I3 "X-LLM-Backend « $backend », ollama attendu"
# shellcheck disable=SC2016
content=$(python3 -c 'import json, sys; print(json.loads(sys.argv[1])["choices"][0]["message"]["content"].strip())' "$body") \
  || fail I3 "réponse illisible : $body"
[[ -n "$content" ]] || fail I3 "réponse vide"
echo "     X-LLM-Backend: $backend, $(($(date +%s) - t0)) s : « $content »"

echo "[OK] I1 à I3 validés en $(($(date +%s) - started)) s"
