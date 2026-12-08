"""Assistant IA : appel à la gateway LLM, configuration depuis l'environnement, erreurs lisibles.

Comme db.py pour MySQL : aucune dépendance à Streamlit, le module se teste seul. L'application
ne parle jamais à un modèle directement : elle passe par le service gateway (API compatible
OpenAI, gateway/gateway.py), qui choisit le backend (Ollama ou OpenRouter) et le vrai modèle.
L'application ne choisit que le mode : auto, ollama ou openrouter.

Toute erreur (configuration, gateway absente, 503, délai dépassé, réponse illisible) devient
une LlmError dont le message s'affiche tel quel : aucune autre exception ne sort de ce module.
"""

import json
import logging
import os
from collections.abc import Iterator
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

MODES = ("auto", "ollama", "openrouter")  # mêmes modes que la gateway
FALSE_VALUES = ("0", "false", "no", "non", "off")
# Réponse courte : un résumé ou une réponse à une question, pas un rapport. La gateway
# plafonne de toute façon (LLM_MAX_TOKENS, 1024 par défaut).
MAX_TOKENS = 350
# Assez bas pour rester factuel ; à 0,2 le petit modèle local répétait la même phrase en boucle
TEMPERATURE = 0.5
CONNECT_TIMEOUT_S = 3.0  # gateway absente : on le sait vite


class LlmError(Exception):
    """L'assistant ne peut pas répondre ; le message est lisible par l'utilisateur."""


@dataclass(frozen=True)
class LlmConfig:
    enabled: bool
    gateway_url: str
    mode: str
    timeout_s: float


def load_config(env: dict[str, str] | None = None) -> LlmConfig:
    """Lit la configuration dans l'environnement (os.environ par défaut).

    AI_ENABLED     false / 0 / non : assistant désactivé, aucune requête (défaut : activé)
    LLM_GATEWAY_URL  adresse de la gateway (défaut : http://gateway:8000, nom du service Compose)
    LLM_MODE       auto, ollama ou openrouter (défaut : auto)
    LLM_TIMEOUT    secondes d'attente maximale entre deux morceaux de réponse (défaut : 60)
    """
    env = os.environ if env is None else env
    enabled = env.get("AI_ENABLED", "true").strip().lower() not in FALSE_VALUES
    mode = env.get("LLM_MODE") or "auto"
    if mode not in MODES:
        raise LlmError(f"LLM_MODE invalide (« {mode} ») : valeurs possibles {', '.join(MODES)}.")
    try:
        timeout_s = float(env.get("LLM_TIMEOUT") or 60)
    except ValueError:
        raise LlmError("LLM_TIMEOUT doit être un nombre de secondes.") from None
    if timeout_s <= 0:
        raise LlmError("LLM_TIMEOUT doit être un nombre de secondes positif.")
    return LlmConfig(
        enabled=enabled,
        gateway_url=(env.get("LLM_GATEWAY_URL") or "http://gateway:8000").rstrip("/"),
        mode=mode,
        timeout_s=timeout_s,
    )


def make_client(config: LlmConfig) -> httpx.Client:
    """Client HTTP vers la gateway ; remplacé par un faux client dans les tests."""
    # Le délai de lecture vaut entre deux morceaux : une réponse longue mais continue n'est
    # pas coupée, une gateway muette l'est au bout de timeout_s.
    timeout = httpx.Timeout(config.timeout_s, connect=CONNECT_TIMEOUT_S)
    return httpx.Client(base_url=config.gateway_url, timeout=timeout)


class ChatStream:
    """Réponse de la gateway, morceau par morceau (streaming).

    S'itère une seule fois : chaque élément est un morceau de texte. `backend` (ollama ou
    openrouter, en-tête X-LLM-Backend) est connu dès que la gateway a répondu.
    """

    def __init__(self, config: LlmConfig, messages: list[dict[str, str]]):
        self.config = config
        self.messages = messages
        self.backend: str | None = None

    def __iter__(self) -> Iterator[str]:
        if not self.config.enabled:
            raise LlmError("Assistant IA désactivé.")
        body = {
            "model": self.config.mode,
            "messages": self.messages,
            "stream": True,
            "temperature": TEMPERATURE,
            "max_tokens": MAX_TOKENS,
        }
        try:
            with (
                make_client(self.config) as client,
                client.stream("POST", "/v1/chat/completions", json=body) as resp,
            ):
                if not resp.is_success:
                    raise LlmError(refusal(resp.status_code, resp.read()))
                self.backend = resp.headers.get("X-LLM-Backend")
                yield from read_events(resp.iter_lines())
        except httpx.TimeoutException:
            raise LlmError(
                f"L'assistant IA n'a pas répondu à temps ({self.config.timeout_s:g} s). "
                "Le modèle est peut-être en cours de chargement : réessayez dans un instant."
            ) from None
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            logger.warning("Gateway IA injoignable : %s", type(exc).__name__)
            raise LlmError(
                f"Service d'IA injoignable ({self.config.gateway_url}). "
                "Vérifiez que le service gateway est démarré."
            ) from None


def refusal(status: int, raw: bytes) -> str:
    """Message lisible pour une réponse en erreur de la gateway."""
    try:
        detail = json.loads(raw)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        detail = None
    logger.warning("La gateway IA a répondu %s : %s", status, detail)
    if status == 503:
        # Aucun backend : Ollama absent ou pas prêt, et pas de clé OpenRouter
        return "Assistant IA indisponible : aucun modèle n'est joignable pour le moment" + (
            f" ({detail})." if detail else "."
        )
    return f"La gateway IA a refusé la requête (erreur {status})" + (
        f" : {detail}." if detail else "."
    )


def read_events(lines: Iterator[str]) -> Iterator[str]:
    """Texte des évènements « data: {…} » d'un flux au format OpenAI, jusqu'à « [DONE] »."""
    for line in lines:
        if not line.startswith("data:"):
            continue  # ligne vide entre deux évènements, commentaire « : … »
        data = line.removeprefix("data:").strip()
        if data == "[DONE]":
            return
        try:
            event = json.loads(data)
        except ValueError:
            raise LlmError("Réponse illisible de la gateway IA.") from None
        if not isinstance(event, dict):
            raise LlmError("Réponse illisible de la gateway IA.")
        if "error" in event:
            # Erreur du backend en cours de génération (modèle déchargé, quota OpenRouter…)
            raise LlmError("La génération s'est interrompue côté modèle : réessayez.")
        for choice in event.get("choices") or []:
            delta = choice.get("delta") if isinstance(choice, dict) else None
            text = delta.get("content") if isinstance(delta, dict) else None
            if isinstance(text, str) and text:
                yield text
