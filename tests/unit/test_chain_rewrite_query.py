from dataclasses import dataclass

import pytest

from backend.core.chains import RAGChain


@dataclass
class FakeResponse:
    content: str


class FakePipeline:
    def invoke(self, payload: dict) -> FakeResponse:
        _ = payload
        return FakeResponse(
            content="Variant A\nVariant B\nVariant C\nVariant D\nVariant E\n"
        )


class FakePrompt:
    def __or__(self, llm):  # noqa: ANN001
        _ = llm
        return FakePipeline()


@pytest.mark.unit
def test_rewrite_query_parses_lines_and_includes_original(mocker, monkeypatch) -> None:
    monkeypatch.setenv("REWRITE_COUNT", "5")
    chain = object.__new__(RAGChain)
    chain.llm = object()
    mocker.patch("backend.core.chains.ChatPromptTemplate.from_template", return_value=FakePrompt())

    original = "Original policy query"
    queries = chain.rewrite_query(original)

    assert queries[:5] == ["Variant A", "Variant B", "Variant C", "Variant D", "Variant E"]
    assert original in queries


@pytest.mark.unit
def test_rewrite_query_defaults_to_two_variants(mocker, monkeypatch) -> None:
    monkeypatch.delenv("REWRITE_COUNT", raising=False)
    chain = object.__new__(RAGChain)
    chain.llm = object()
    mocker.patch("backend.core.chains.ChatPromptTemplate.from_template", return_value=FakePrompt())

    queries = chain.rewrite_query("Original policy query")

    assert queries == ["Variant A", "Variant B", "Original policy query"]


@pytest.mark.unit
def test_rewrite_query_zero_skips_llm_call(monkeypatch) -> None:
    monkeypatch.setenv("REWRITE_COUNT", "0")
    chain = object.__new__(RAGChain)
    chain.llm = None  # would fail if the LLM were called

    assert chain.rewrite_query("Original policy query") == ["Original policy query"]
