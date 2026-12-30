"""When Gemini and Groq are down, the free backups and a bounded wait come before the weak local model."""
import json
import types

import pytest

from rlt import llm as L
from rlt.config import Config


def resp(status=200, body=None):
    text = json.dumps(body or {})
    return types.SimpleNamespace(status_code=status, text=text, json=lambda: json.loads(text))


def chat(text='{"ok": 1}'):
    return resp(200, {"choices": [{"message": {"content": text}}]})


class P(L.Provider):
    def __init__(self, name, *results):
        self.name, self.results, self.calls = name, list(results), 0

    def ask(self, system, prompt, images=None):
        self.calls += 1
        r = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(r, Exception):
            raise r
        return r


def busy(name, code=503):
    with pytest.raises(L.ProviderError) as e:
        L._check(resp(code), name)
    return e.value


@pytest.fixture
def clock(monkeypatch):
    t = types.SimpleNamespace(now=1000.0, slept=0.0)

    def sleep(s):
        t.now += s
        t.slept += s
    monkeypatch.setattr(L.time, "sleep", sleep)
    monkeypatch.setattr(L.time, "time", lambda: t.now)
    return t


def cfg(**kw):
    c = Config()
    c.llm_pause, c.quota_wait, c.llm_wait_total = 0, 0, 1800
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def test_waits_for_a_busy_provider_before_the_weak_model(clock):
    gemini, weak = P("gemini", busy("gemini"), '{"ok": 1}'), P("ollama", '{"ok": 2}')
    data, name = L.Chain(cfg(), [gemini, weak]).ask_json("s", "p")
    assert (data, name) == ({"ok": 1}, "gemini")
    assert weak.calls == 0 and clock.slept > 0


def test_no_wait_when_a_backup_answers(clock):
    gemini, backup = P("gemini", busy("gemini")), P("openrouter", '{"ok": 2}')
    assert L.Chain(cfg(), [gemini, backup]).ask_json("s", "p")[1] == "openrouter"
    assert clock.slept == 0


def test_total_wait_is_bounded_for_the_whole_run(clock):
    chain = L.Chain(cfg(), [P("gemini", busy("gemini")), P("ollama", '{"ok": 2}')])
    for _ in range(5):
        assert chain.ask_json("s", "p")[1] == "ollama"
    assert clock.slept <= 1800


def test_a_busy_spell_does_not_drop_the_provider_for_the_run(clock):
    gemini = P("gemini", *[busy("gemini")] * 6, '{"ok": 1}')
    chain = L.Chain(cfg(llm_wait_total=0), [gemini, P("ollama", '{"ok": 2}')])
    names = [chain.ask_json("s", "p")[1] for _ in range(7)]
    assert names[-1] == "gemini"


def test_no_wait_when_nothing_can_recover(clock):
    chain = L.Chain(cfg(), [P("mistral", busy("mistral", 402)), P("ollama", '{"ok": 2}')])
    assert chain.ask_json("s", "p")[1] == "ollama"
    assert clock.slept == 0


def test_payment_required_stops_that_provider():
    assert busy("mistral", 402).fatal


def _openrouter(**kw):
    c = cfg(openrouter_key="k", llm_order="openrouter", **kw)
    return L.build(c)[0]


def test_openrouter_sends_its_free_models_as_fallbacks(monkeypatch):
    sent = []
    monkeypatch.setattr(L.requests, "post", lambda url, **k: sent.append(k["json"]) or chat())
    _openrouter(openrouter_model="a/x:free,b/y:free").ask("s", "p")
    assert sent[0]["models"] == ["a/x:free", "b/y:free"] and "model" not in sent[0]


def test_openrouter_never_moves_to_a_paid_model(monkeypatch):
    sent = []

    def post(url, **k):
        sent.append(k["json"])
        return resp(404, {"error": {"message": "No endpoints found"}}) if len(sent) == 1 else chat()
    listed = {"data": [{"id": "openai/gpt-oss-120b"}, {"id": "google/gemma-4-26b-a4b-it:free"}]}
    monkeypatch.setattr(L.requests, "post", post)
    monkeypatch.setattr(L.requests, "get", lambda url, **k: resp(200, listed))
    _openrouter(openrouter_model="gone/z:free").ask("s", "p")
    assert sent[1]["model"] == "google/gemma-4-26b-a4b-it:free"


def test_default_openrouter_models_are_all_free():
    ids = Config().openrouter_model.split(",")
    assert 1 <= len(ids) <= 3 and all(i.endswith(":free") or i == "openrouter/free" for i in ids)


@pytest.mark.parametrize("result", [{"response": '{"ok": 1}'}, {"choices": [{"message": {"content": '{"ok": 1}'}}]}])
def test_cloudflare_reads_both_reply_shapes(monkeypatch, result):
    monkeypatch.setattr(L.requests, "post", lambda url, **k: resp(200, {"result": result}))
    assert L.Cloudflare("http://x", "a", "t", "m").ask("s", "p") == '{"ok": 1}'


def test_check_reports_each_provider(capsys):
    ps = [P("gemini", '{"ok": true}'), P("openrouter", busy("openrouter", 402)), P("ollama", '{"ok": true}')]
    assert L.check_providers(ps) == 1
    out = capsys.readouterr().out
    assert "gemini: ok" in out and "openrouter: FAILED" in out and "ollama" not in out


def test_check_passes_when_configured_ones_work_and_names_missing_keys(capsys):
    no_key = P("mistral", "x")
    no_key.available = lambda: False
    assert L.check_providers([P("gemini", '{"ok": true}'), no_key]) == 0
    assert "mistral: no key" in capsys.readouterr().out


def test_strongest_model_is_asked_first():
    assert [p.name for p in L.build(Config())] == [
        "gemini", "gemini2", "openrouter", "cloudflare", "groq", "mistral", "ollama"]


def test_check_calls_a_busy_provider_busy_not_broken(capsys):
    assert L.check_providers([P("gemini", busy("gemini"))]) == 0
    assert "gemini: busy now" in capsys.readouterr().out


def test_check_names_the_model_that_answered(monkeypatch, capsys):
    reply = resp(200, {"model": "b/y:free", "choices": [{"message": {"content": '{"ok": 1}'}}]})
    monkeypatch.setattr(L.requests, "post", lambda url, **k: reply)
    L.check_providers([_openrouter(openrouter_model="a/x:free,b/y:free")])
    assert "openrouter: ok (b/y:free)" in capsys.readouterr().out
