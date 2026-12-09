"""Gateway LLM : routage des trois modes, bascule et cache de disponibilité (backends simulés)."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from gateway import OllamaProbe, Settings, create_app

OLLAMA = "http://pc:11434"
OPENROUTER = "https://or.test/api/v1"
MESSAGES = [{"role": "user", "content": "bonjour"}]
SSE_CHUNKS = [b'data: {"choices":[{"delta":{"content":"Pa"}}]}\n\n', b"data: [DONE]\n\n"]


class SseStream(httpx.AsyncByteStream):
    """Réponse SSE découpée en morceaux, comme un vrai flux Ollama."""

    def __init__(self, chunks: list[bytes]):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


class FakeBackends:
    """Ollama et OpenRouter simulés ; chaque appel est enregistré."""

    def __init__(
        self,
        ollama_up=True,
        model_installed=True,
        ollama_chat_status=200,
        sse=False,
        ollama_chat_down=False,
        openrouter_status=200,
    ):
        self.ollama_up = ollama_up
        self.model_installed = model_installed
        self.ollama_chat_status = ollama_chat_status
        # Sonde réussie puis Ollama injoignable au moment de la génération (PC éteint entre-temps)
        self.ollama_chat_down = ollama_chat_down
        self.openrouter_status = openrouter_status
        self.sse = sse
        self.sent: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.sent.append(request)
        if url.startswith(OLLAMA):
            return self.ollama(url)
        return httpx.Response(self.openrouter_status, json={"backend": "openrouter"})

    def ollama(self, url: str) -> httpx.Response:
        if not self.ollama_up:
            raise httpx.ConnectTimeout("PC éteint")
        if url.endswith("/api/tags"):
            models = [{"name": "qwen3:8b"}] if self.model_installed else []
            return httpx.Response(200, json={"models": models})
        if self.ollama_chat_down:
            raise httpx.ConnectError("PC éteint pendant la requête")
        if self.sse:
            return httpx.Response(
                200, headers={"content-type": "text/event-stream"}, stream=SseStream(SSE_CHUNKS)
            )
        return httpx.Response(self.ollama_chat_status, json={"backend": "ollama"})

    @property
    def calls(self) -> list[str]:
        return [str(r.url) for r in self.sent]

    def count(self, suffix: str) -> int:
        return sum(url.endswith(suffix) for url in self.calls)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make_client(
    backends: FakeBackends, key="fake-key-for-tests", clock=None, rpm=10
) -> TestClient:
    settings = Settings(
        ollama_url=OLLAMA,
        ollama_model="qwen3:8b",
        openrouter_url=OPENROUTER,
        openrouter_model="vendor/model",
        openrouter_key=key,
        max_tokens=512,
        openrouter_rpm=rpm,
    )
    app = create_app(settings, transport=httpx.MockTransport(backends), clock=clock or Clock())
    return TestClient(app)


def chat(client: TestClient, mode: str | None, **extra) -> httpx.Response:
    body = {"messages": MESSAGES, **extra}
    if mode is not None:
        body["model"] = mode
    return client.post("/v1/chat/completions", json=body)


@pytest.mark.parametrize("mode", ["auto", None])
def test_auto_uses_ollama_when_available(mode):
    resp = chat(make_client(FakeBackends()), mode)
    assert resp.status_code == 200
    assert resp.headers["X-LLM-Backend"] == "ollama"
    assert resp.headers["X-LLM-Model"] == "qwen3:8b"


@pytest.mark.parametrize(
    "backends",
    [FakeBackends(ollama_up=False), FakeBackends(model_installed=False)],
    ids=["pc-eteint", "modele-absent"],
)
def test_auto_falls_back_to_openrouter(backends):
    resp = chat(make_client(backends), "auto")
    assert resp.headers["X-LLM-Backend"] == "openrouter"
    assert resp.json() == {"backend": "openrouter"}


def test_auto_falls_back_when_ollama_fails_after_probe():
    backends = FakeBackends(ollama_chat_status=500)
    resp = chat(make_client(backends), "auto")
    assert resp.headers["X-LLM-Backend"] == "openrouter"
    assert backends.calls.count(f"{OLLAMA}/v1/chat/completions") == 1  # pas de nouvel essai


def test_auto_without_key_and_without_ollama_is_503():
    resp = chat(make_client(FakeBackends(ollama_up=False), key=""), "auto")
    assert resp.status_code == 503
    assert "OpenRouter n'est pas configuré" in resp.json()["error"]["message"]


def test_auto_without_key_uses_ollama_alone():
    backends = FakeBackends()
    resp = chat(make_client(backends, key=""), "auto")
    assert resp.headers["X-LLM-Backend"] == "ollama"
    assert not any(url.startswith(OPENROUTER) for url in backends.calls)


def test_auto_falls_back_when_ollama_drops_after_probe():
    backends, clock = FakeBackends(ollama_chat_down=True), Clock()
    client = make_client(backends, clock=clock)
    assert chat(client, "auto").headers["X-LLM-Backend"] == "openrouter"
    # Sonde invalidée : la requête suivante revérifie Ollama sans attendre la fin du TTL
    chat(client, "auto")
    assert backends.count("/api/tags") == 2


def test_ollama_mode_uses_the_gateway_model():
    backends = FakeBackends()
    resp = chat(make_client(backends), "ollama")
    assert resp.status_code == 200
    assert resp.headers["X-LLM-Backend"] == "ollama"
    assert resp.json() == {"backend": "ollama"}
    assert sent_body(backends)["model"] == "qwen3:8b"
    assert backends.calls[-1] == f"{OLLAMA}/v1/chat/completions"


def test_ollama_mode_unreachable_during_request_is_502():
    resp = chat(make_client(FakeBackends(ollama_chat_down=True)), "ollama")
    assert resp.status_code == 502
    assert "ollama" in resp.json()["error"]["message"]


def test_ollama_mode_never_uses_openrouter():
    backends = FakeBackends(ollama_up=False)
    resp = chat(make_client(backends), "ollama")
    assert resp.status_code == 503
    assert "indisponible" in resp.json()["error"]["message"]
    assert not any(url.startswith(OPENROUTER) for url in backends.calls)


def test_ollama_mode_relays_ollama_error_without_fallback():
    resp = chat(make_client(FakeBackends(ollama_chat_status=500)), "ollama")
    assert resp.status_code == 500
    assert resp.headers["X-LLM-Backend"] == "ollama"


def test_openrouter_mode_skips_ollama():
    backends = FakeBackends()
    resp = chat(make_client(backends), "openrouter")
    assert resp.headers["X-LLM-Backend"] == "openrouter"
    assert backends.calls == [f"{OPENROUTER}/chat/completions"]


def test_openrouter_mode_without_key_is_503():
    assert chat(make_client(FakeBackends(), key=""), "openrouter").status_code == 503


def test_openrouter_error_is_relayed_without_trying_ollama():
    backends = FakeBackends(openrouter_status=429)
    resp = chat(make_client(backends), "openrouter")
    assert resp.status_code == 429
    assert resp.headers["X-LLM-Backend"] == "openrouter"
    assert not any(url.startswith(OLLAMA) for url in backends.calls)


def test_real_model_and_key_are_set_by_the_gateway():
    backends = FakeBackends()
    chat(make_client(backends), "openrouter", temperature=0.2)
    sent = backends.sent[-1]
    assert sent.headers["Authorization"] == "Bearer fake-key-for-tests"
    assert b'"model":"vendor/model"' in sent.content
    assert b'"temperature":0.2' in sent.content


def test_probe_result_is_cached_until_ttl():
    backends, clock = FakeBackends(ollama_up=False), Clock()
    client = make_client(backends, clock=clock)
    chat(client, "auto")
    chat(client, "auto")
    assert backends.count("/api/tags") == 1
    clock.now = 31
    backends.ollama_up = True
    assert chat(client, "auto").headers["X-LLM-Backend"] == "ollama"


@pytest.mark.parametrize(
    "body",
    [
        {"model": "auto"},
        {"model": "inconnu", "messages": MESSAGES},
        {"messages": MESSAGES, "max_tokens": "beaucoup"},
        {"messages": MESSAGES, "max_tokens": 0},
    ],
    ids=["sans-messages", "mode-inconnu", "max-tokens-texte", "max-tokens-nul"],
)
def test_invalid_requests_are_400(body):
    resp = make_client(FakeBackends()).post("/v1/chat/completions", json=body)
    assert resp.status_code == 400


def test_health_and_backends_status():
    client = make_client(FakeBackends(ollama_up=False), key="")
    assert client.get("/health").json() == {"status": "ok"}
    status = client.get("/v1/backends").json()
    assert status["ollama"] == {"available": False, "model": "qwen3:8b"}
    assert status["openrouter"]["configured"] is False


def test_backends_status_when_both_are_ready():
    status = make_client(FakeBackends()).get("/v1/backends").json()
    assert status["modes"] == ["auto", "ollama", "openrouter"]
    assert status["ollama"] == {"available": True, "model": "qwen3:8b"}
    assert status["openrouter"] == {
        "configured": True,
        "model": "vendor/model",
        "requests_per_minute": 10,
    }


def test_concurrent_requests_share_one_probe():
    backends = FakeBackends()
    client = httpx.AsyncClient(transport=httpx.MockTransport(backends))
    probe = OllamaProbe(client, Settings(ollama_url=OLLAMA, ollama_model="qwen3:8b"), Clock())

    async def burst():
        return await asyncio.gather(*(probe.available() for _ in range(5)))

    assert asyncio.run(burst()) == [True] * 5
    assert backends.count("/api/tags") == 1


def test_sse_stream_is_relayed_unchanged():
    resp = chat(make_client(FakeBackends(sse=True)), "ollama", stream=True)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.content == b"".join(SSE_CHUNKS)


def test_oversized_body_is_413():
    huge = [{"role": "user", "content": "x" * 1_100_000}]
    resp = make_client(FakeBackends()).post("/v1/chat/completions", json={"messages": huge})
    assert resp.status_code == 413


def test_non_numeric_content_length_is_400():
    resp = make_client(FakeBackends()).post(
        "/v1/chat/completions", content=b"{}", headers={"content-length": "abc"}
    )
    assert resp.status_code == 400


def sent_body(backends: FakeBackends) -> dict:
    return json.loads(backends.sent[-1].content)


@pytest.mark.parametrize(("asked", "sent"), [(None, 512), (100, 100), (100_000, 512)])
def test_max_tokens_is_capped(asked, sent):
    backends = FakeBackends()
    extra = {} if asked is None else {"max_tokens": asked}
    chat(make_client(backends), "openrouter", **extra)
    assert sent_body(backends)["max_tokens"] == sent


def test_only_whitelisted_fields_are_forwarded():
    backends = FakeBackends()
    chat(make_client(backends), "openrouter", models=["vendor/cher"], provider={"x": 1}, top_p=0.9)
    assert set(sent_body(backends)) == {"messages", "model", "max_tokens", "top_p"}


@pytest.mark.parametrize("value", ["0", "-5"])
def test_invalid_max_tokens_setting_is_refused_at_startup(monkeypatch, value):
    monkeypatch.setenv("LLM_MAX_TOKENS", value)
    with pytest.raises(ValueError, match="LLM_MAX_TOKENS"):
        Settings.from_env()


# --------------------------------------------------------------------------- #
# Limite de requêtes OpenRouter (OPENROUTER_RPM) : la clé de la prod publique est protégée
# --------------------------------------------------------------------------- #


def test_openrouter_requests_are_limited_per_minute():
    backends, clock = FakeBackends(), Clock()
    client = make_client(backends, clock=clock, rpm=2)
    assert [chat(client, "openrouter").status_code for _ in range(3)] == [200, 200, 429]
    assert backends.count("/chat/completions") == 2  # la 3e n'est jamais partie
    clock.now = 60  # une minute plus tard, la fenêtre s'est vidée
    assert chat(client, "openrouter").status_code == 200


def test_limit_answer_is_readable_and_gives_the_wait():
    clock = Clock()
    client = make_client(FakeBackends(), clock=clock, rpm=1)
    chat(client, "openrouter")
    clock.now = 20
    resp = chat(client, "openrouter")
    assert resp.status_code == 429
    assert resp.headers["Retry-After"] == "40"
    assert "limite OpenRouter atteinte (1 requêtes/min)" in resp.json()["error"]["message"]


def test_limit_also_covers_the_auto_fallback():
    client = make_client(FakeBackends(ollama_up=False), rpm=1)
    assert chat(client, "auto").headers["X-LLM-Backend"] == "openrouter"
    assert chat(client, "auto").status_code == 429


def test_limit_does_not_count_ollama_requests():
    backends = FakeBackends()
    client = make_client(backends, rpm=1)
    assert all(chat(client, "ollama").status_code == 200 for _ in range(3))
    assert chat(client, "openrouter").status_code == 200


def test_zero_means_no_limit():
    client = make_client(FakeBackends(), rpm=0)
    assert all(chat(client, "openrouter").status_code == 200 for _ in range(15))


def test_openrouter_answer_names_its_model():
    resp = chat(make_client(FakeBackends()), "openrouter")
    assert resp.headers["X-LLM-Model"] == "vendor/model"


@pytest.mark.parametrize(("value", "expected"), [("", 10), ("0", 0), ("30", 30)])
def test_rpm_is_read_from_the_environment(monkeypatch, value, expected):
    monkeypatch.setenv("OPENROUTER_RPM", value)
    assert Settings.from_env().openrouter_rpm == expected


def test_negative_rpm_is_refused_at_startup(monkeypatch):
    monkeypatch.setenv("OPENROUTER_RPM", "-1")
    with pytest.raises(ValueError, match="OPENROUTER_RPM"):
        Settings.from_env()
