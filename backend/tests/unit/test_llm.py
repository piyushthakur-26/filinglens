import pytest
from pydantic import BaseModel

from backend.app.settings import Settings
from backend.llm.base import (
    BudgetExceededError,
    LLMError,
    LLMResponse,
    LLMUsage,
    RenderedPrompt,
    TransientLLMError,
    complete_structured,
    parse_json_object,
)
from backend.llm.chain import FallbackLLM, MeteredLLM, UsageMeter, estimate_cost_usd
from backend.llm.factory import build_llm
from backend.llm.fake import FakeLLM
from backend.llm.prompts import all_prompt_ids, load_prompt, render


class Out(BaseModel):
    answer: int


class Scripted:
    def __init__(self, name, replies):
        self.name, self.model, self.replies, self.calls = name, f"{name}-m", list(replies), 0

    def complete(self, prompt, *, json_schema=None):
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return LLMResponse(reply, LLMUsage(prompt.prompt_id, self.name, self.model, 100, 20))


P = RenderedPrompt("t", 1, "sys", "user")


def test_parse_json_object_tolerates_fences_and_prose():
    assert parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_object('Sure! {"a": 2} hope that helps') == {"a": 2}


def test_structured_repair_then_success():
    llm = Scripted("x", ["not json", '{"answer": 3}'])
    out, usages = complete_structured(llm, P, Out)
    assert out.answer == 3 and len(usages) == 2


def test_structured_gives_up():
    with pytest.raises(LLMError):
        complete_structured(Scripted("x", ["{}", "{}"]), P, Out)


def test_transient_error_falls_back_immediately():
    # An overloaded model isn't retried while another provider is available: fall through fast.
    a = Scripted("a", [TransientLLMError("503 high demand")])
    b = Scripted("b", ['{"answer": 1}'])
    resp = FallbackLLM([a, b], retries=2, base_delay_s=0).complete(P)
    assert resp.usage.provider == "b" and a.calls == 1


def test_last_provider_is_retried_with_backoff():
    a = Scripted("a", [TransientLLMError("503")])
    b = Scripted("b", [TransientLLMError("429"), TransientLLMError("429"), "ok"])
    assert FallbackLLM([a, b], retries=2, base_delay_s=0).complete(P).text == "ok"
    assert a.calls == 1 and b.calls == 3


def test_gemini_model_list_becomes_a_chain():
    from backend.app.settings import Settings
    from backend.llm.factory import build_llm

    s = Settings(llm_provider="auto", gemini_api_key="k", gemini_model="m1, m2,m3", groq_api_key=None)
    llm = build_llm(s)
    assert [p.model for p in llm.providers] == ["m1", "m2", "m3"]


def test_fallback_permanent_error_skips_retries():
    a = Scripted("a", [LLMError("400")])
    b = Scripted("b", ["ok"])
    assert FallbackLLM([a, b], retries=3, base_delay_s=0).complete(P).text == "ok"
    assert a.calls == 1


def test_fallback_all_fail():
    with pytest.raises(LLMError, match="all LLM providers failed"):
        FallbackLLM([Scripted("a", [LLMError("x")])], retries=0).complete(P)


def test_meter_budget():
    meter = UsageMeter(token_budget=150)
    llm = MeteredLLM(Scripted("gemini", ["a", "b"]), meter)
    llm.complete(P)
    assert meter.total_tokens == 120 and meter.cost_usd > 0
    llm.complete(P)
    with pytest.raises(BudgetExceededError):
        llm.complete(P)
    assert meter.summary()["llm_calls"] == 2


def test_cost_estimate_fake_is_free():
    assert estimate_cost_usd(LLMUsage("p", "fake", "m", 1000, 1000)) == 0


def test_fake_llm_scripted_and_missing_handler():
    fake = FakeLLM(scripted={"t": ['{"answer": 7}']})
    assert fake.complete(P).text == '{"answer": 7}'
    with pytest.raises(LLMError):
        fake.complete(RenderedPrompt("no_such_prompt", 1, "", ""))


def test_prompts_load_and_render():
    ids = all_prompt_ids()
    assert "extract_financials" in ids
    for prompt_id in ids:
        assert load_prompt(prompt_id).version >= 1
    rendered = render("extract_financials", page_text="X", doc_year=2025, metrics={"revenue": "Revenue"})
    assert "revenue: Revenue" in rendered.user and rendered.variables["doc_year"] == 2025


def test_build_llm_modes():
    assert isinstance(build_llm(Settings(llm_provider="fake")), FakeLLM)
    with pytest.raises(LLMError):
        build_llm(Settings(llm_provider="auto", gemini_api_key=None, groq_api_key=None))
    chain = build_llm(Settings(llm_provider="auto", groq_api_key="k"))  # type: ignore[arg-type]
    assert isinstance(chain, FallbackLLM) and chain.providers[0].name == "groq"
    byok = build_llm(Settings(llm_provider="fake"), user_gemini_key="user-key")
    assert byok.providers[0].name == "gemini"  # type: ignore[attr-defined]
