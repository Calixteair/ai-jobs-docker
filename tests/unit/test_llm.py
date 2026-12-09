"""Tests du client de la gateway IA (app/llm.py), gateway remplacée par un faux transport."""

import dataclasses
import json

import httpx
import llm
import pytest

CONFIG = llm.LlmConfig(enabled=True, gateway_url="http://gateway:8000", mode="auto", timeout_s=5)
MESSAGES = [{"role": "user", "content": "Bonjour"}]


def sse(*texts: str) -> bytes:
    """Flux au format OpenAI, tel que la gateway le relaie : un évènement par morceau."""
    events = [{"choices": [{"index": 0, "delta": {"content": text}}]} for text in texts]
    body = "".join(f"data: {json.dumps(event)}\n\n" for event in events) + "data: [DONE]\n\n"
    return body.encode()


class FakeGateway:
    """Fausse gateway : `handler` reçoit chaque requête et rend la réponse."""

    def __init__(self, monkeypatch):
        self.monkeypatch = monkeypatch
        self.requests: list[httpx.Request] = []

    def __call__(self, handler) -> None:
        def record(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request)

        transport = httpx.MockTransport(record)
        self.monkeypatch.setattr(
            llm,
            "make_client",
            lambda config: httpx.Client(transport=transport, base_url=config.gateway_url),
        )


@pytest.fixture
def gateway(monkeypatch):
    """`gateway(handler)` remplace la gateway ; les requêtes reçues sont dans `gateway.requests`."""
    return FakeGateway(monkeypatch)


def answer(config=CONFIG) -> tuple[str, llm.ChatStream]:
    stream = llm.ChatStream(config, MESSAGES)
    return "".join(stream), stream


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #


def test_defaults_target_the_gateway_service():
    config = llm.load_config({})

    assert config == llm.LlmConfig(
        enabled=True, gateway_url="http://gateway:8000", mode="auto", timeout_s=120
    )


def test_configuration_is_read_from_the_environment():
    env = {
        "AI_ENABLED": "true",
        "LLM_GATEWAY_URL": "http://autre:9000/",
        "LLM_MODE": "ollama",
        "LLM_TIMEOUT": "20",
    }

    config = llm.load_config(env)

    assert (config.gateway_url, config.mode, config.timeout_s) == (
        "http://autre:9000",
        "ollama",
        20,
    )


@pytest.mark.parametrize("value", ["false", "False", "0", "non", "off"])
def test_ai_can_be_disabled(value):
    assert not llm.load_config({"AI_ENABLED": value}).enabled


def test_unknown_mode_is_refused():
    with pytest.raises(llm.LlmError, match="LLM_MODE"):
        llm.load_config({"LLM_MODE": "gpt-4"})


@pytest.mark.parametrize("value", ["abc", "0", "-5"])
def test_invalid_timeout_is_refused(value):
    with pytest.raises(llm.LlmError, match="LLM_TIMEOUT"):
        llm.load_config({"LLM_TIMEOUT": value})


# --------------------------------------------------------------------------- #
# Appel à la gateway
# --------------------------------------------------------------------------- #


def test_answer_is_streamed_piece_by_piece(gateway):
    gateway(lambda request: httpx.Response(200, content=sse("Les ", "salaires ", "montent.")))

    stream = llm.ChatStream(CONFIG, MESSAGES)

    assert list(stream) == ["Les ", "salaires ", "montent."]


def test_request_follows_the_gateway_api(gateway):
    gateway(lambda request: httpx.Response(200, content=sse("ok")))

    answer()

    request = gateway.requests[0]
    body = json.loads(request.content)
    assert (request.method, request.url.path) == ("POST", "/v1/chat/completions")
    # Le mode va dans « model » : c'est la gateway qui choisit le vrai modèle
    assert body["model"] == "auto"
    assert body["messages"] == MESSAGES
    assert body["stream"] is True
    assert body["max_tokens"] == llm.MAX_TOKENS


def test_backend_that_answered_is_known(gateway):
    gateway(
        lambda request: httpx.Response(
            200, content=sse("ok"), headers={"X-LLM-Backend": "openrouter"}
        )
    )

    _, stream = answer()

    assert stream.backend == "openrouter"


def test_disabled_ai_sends_no_request(gateway):
    gateway(lambda request: httpx.Response(200, content=sse("ok")))
    disabled = llm.LlmConfig(
        enabled=False, gateway_url="http://gateway:8000", mode="auto", timeout_s=5
    )

    with pytest.raises(llm.LlmError, match="désactivé"):
        answer(disabled)

    assert gateway.requests == []


def test_no_backend_available_is_explained(gateway):
    """503 de la gateway : ni Ollama, ni OpenRouter."""
    detail = "Ollama est indisponible et OpenRouter n'est pas configuré"
    gateway(lambda request: httpx.Response(503, json={"error": {"message": detail}}))

    with pytest.raises(llm.LlmError, match="indisponible") as error:
        answer()

    assert detail in str(error.value)


def test_other_gateway_errors_give_their_status(gateway):
    gateway(lambda request: httpx.Response(502, text="Bad Gateway"))

    with pytest.raises(llm.LlmError, match="erreur 502"):
        answer()


def test_timeout_is_explained(gateway):
    def slow(request):
        raise httpx.ReadTimeout("délai dépassé", request=request)

    gateway(slow)

    with pytest.raises(llm.LlmError, match="pas répondu à temps"):
        answer()


def test_missing_gateway_is_explained(gateway):
    def refused(request):
        raise httpx.ConnectError("connexion refusée", request=request)

    gateway(refused)

    with pytest.raises(llm.LlmError, match="injoignable"):
        answer()


def test_unreachable_address_is_explained_without_mock():
    """Vraie connexion vers un port fermé : même message, aucune autre exception."""
    config = llm.LlmConfig(enabled=True, gateway_url="http://127.0.0.1:9", mode="auto", timeout_s=2)

    with pytest.raises(llm.LlmError, match="injoignable"):
        answer(config)


def test_invalid_gateway_url_is_explained():
    config = llm.LlmConfig(enabled=True, gateway_url="pas une url", mode="auto", timeout_s=2)

    with pytest.raises(llm.LlmError):
        answer(config)


def test_error_during_generation_is_explained(gateway):
    body = sse("Début").replace(b"data: [DONE]", b'data: {"error": {"message": "quota"}}')
    gateway(lambda request: httpx.Response(200, content=body))

    with pytest.raises(llm.LlmError, match="interrompue"):
        answer()


@pytest.mark.parametrize("data", [b"data: pas du json\n\n", b"data: [1, 2]\n\n"])
def test_unreadable_answer_is_explained(gateway, data):
    gateway(lambda request: httpx.Response(200, content=data))

    with pytest.raises(llm.LlmError, match="illisible"):
        answer()


def test_events_without_text_are_skipped():
    lines = [
        ": commentaire",
        "",
        'data: {"choices": [{"delta": {"role": "assistant"}}]}',
        'data: {"choices": [{"delta": {"content": "Texte"}}]}',
        'data: {"choices": [{"delta": "inattendu"}]}',
        "data: [DONE]",
        'data: {"choices": [{"delta": {"content": "après la fin"}}]}',
    ]

    assert list(llm.read_events(iter(lines))) == ["Texte"]


# --------------------------------------------------------------------------- #
# Mode choisi par l'utilisateur, « via … », limite OpenRouter, état des backends
# --------------------------------------------------------------------------- #


def with_mode(mode: str) -> llm.LlmConfig:
    return dataclasses.replace(CONFIG, mode=mode)


def test_chosen_mode_and_generation_settings_are_sent(gateway):
    gateway(lambda request: httpx.Response(200, content=sse("{}")))

    "".join(llm.ChatStream(with_mode("ollama"), MESSAGES, max_tokens=150, temperature=0.0))

    body = json.loads(gateway.requests[0].content)
    assert (body["model"], body["max_tokens"], body["temperature"]) == ("ollama", 150, 0.0)


def test_model_that_answered_is_known(gateway):
    headers = {"X-LLM-Backend": "openrouter", "X-LLM-Model": "vendor/model"}
    gateway(lambda request: httpx.Response(200, content=sse("ok"), headers=headers))

    _, stream = answer()

    assert stream.model == "vendor/model"
    assert stream.via == "via OpenRouter (vendor/model) — secours, Ollama indisponible"


@pytest.mark.parametrize(
    ("mode", "backend", "model", "label"),
    [
        ("auto", "ollama", "qwen2.5:0.5b", "via Ollama (qwen2.5:0.5b)"),
        ("ollama", "ollama", "qwen2.5:0.5b", "via Ollama (qwen2.5:0.5b)"),
        ("openrouter", "openrouter", "vendor/model", "via OpenRouter (vendor/model)"),
        ("auto", "openrouter", None, "via OpenRouter — secours, Ollama indisponible"),
        ("auto", None, None, "via la gateway IA (backend inconnu)"),
        ("auto", "autre", "x", "via la gateway IA (backend inconnu)"),
    ],
)
def test_via_label(mode, backend, model, label):
    assert llm.via_label(mode, backend, model) == label


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("ollama", "Ollama indisponible : choisissez OpenRouter ou le mode avec secours."),
        ("openrouter", "OpenRouter n'est pas configuré sur ce serveur"),
        ("auto", "Assistant IA indisponible"),
    ],
)
def test_unavailable_mode_is_explained(gateway, mode, message):
    gateway(lambda request: httpx.Response(503, json={"error": {"message": "indisponible"}}))

    with pytest.raises(llm.LlmError, match=message):
        answer(with_mode(mode))


@pytest.mark.parametrize(
    ("mode", "advice"), [("openrouter", " ou choisissez Ollama."), ("ollama", "minute.")]
)
def test_openrouter_limit_is_explained(gateway, mode, advice):
    gateway(lambda request: httpx.Response(429, json={"error": {"message": "limite"}}))

    with pytest.raises(llm.LlmError, match="Trop de requêtes envoyées à OpenRouter") as error:
        answer(with_mode(mode))

    assert str(error.value).endswith(advice)


STATUS = {
    "modes": ["auto", "ollama", "openrouter"],
    "ollama": {"available": False, "model": "qwen2.5:0.5b"},
    "openrouter": {"configured": True, "model": "vendor/model", "requests_per_minute": 10},
}


def test_status_of_the_backends_is_read(gateway):
    gateway(lambda request: httpx.Response(200, json=STATUS))

    status = llm.fetch_status(CONFIG)

    assert (gateway.requests[0].method, gateway.requests[0].url.path) == ("GET", "/v1/backends")
    assert status == llm.BackendsStatus(False, "qwen2.5:0.5b", True, "vendor/model", 10)
    assert [status.usable(mode) for mode in llm.MODES] == [True, False, True]


def unreachable(request):
    raise httpx.ConnectError("gateway absente", request=request)


@pytest.mark.parametrize(
    "handler",
    [
        lambda request: httpx.Response(200, json={"ollama": "?"}),
        lambda request: httpx.Response(200, text="pas du JSON"),
        lambda request: httpx.Response(500),
        unreachable,
    ],
    ids=["incomplet", "illisible", "500", "absente"],
)
def test_unknown_status_is_a_readable_error(gateway, handler):
    gateway(handler)

    with pytest.raises(llm.LlmError, match="Gateway IA injoignable"):
        llm.fetch_status(CONFIG)


def test_disabled_ai_does_not_ask_the_status(gateway):
    gateway(lambda request: httpx.Response(200, json=STATUS))

    with pytest.raises(llm.LlmError, match="désactivé"):
        llm.fetch_status(dataclasses.replace(CONFIG, enabled=False))

    assert gateway.requests == []
