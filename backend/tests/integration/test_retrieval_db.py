import pytest

from backend.retrieval.models import HashEmbedder, OverlapReranker
from backend.retrieval.search import Filters, Retriever

pytestmark = pytest.mark.integration


@pytest.fixture
def retriever(settings):
    return Retriever(settings, HashEmbedder(384), OverlapReranker())


@pytest.mark.parametrize("mode", ["keyword", "vector", "hybrid"])
def test_modes_return_ranked_chunks(retriever, mode):
    results = retriever.search(
        "Globex revenue from operations", Filters(corpora=("fixture",)), k=5, mode=mode, rerank=False
    )
    assert results
    assert all(r.page >= 1 and r.content for r in results)
    assert results == sorted(results, key=lambda r: r.score, reverse=True)


def test_hybrid_rerank_finds_statement_page(retriever):
    results = retriever.search("What was Globex's net profit for FY25?", Filters(tickers=("GLOBEX",)), k=3)
    assert (results[0].ticker, results[0].fiscal_year, results[0].page) == ("GLOBEX", 2025, 4)
    assert results[0].citation_label == "Globex Ltd Annual Report FY25 · p.4"


def test_filters_are_exact(retriever):
    results = retriever.search("revenue", Filters(tickers=("ACME",), fiscal_years=(2024,)), k=10)
    assert results and {(r.ticker, r.fiscal_year) for r in results} == {("ACME", 2024)}
    assert retriever.search("revenue", Filters(tickers=("NOPE",)), k=5) == []


def test_keyword_query_with_only_stopwords(retriever):
    assert retriever.search("the of and", Filters(), k=5, mode="keyword") == []


def test_embedder_mismatch_detected(settings):
    other = Retriever(settings, HashEmbedder(128))
    with pytest.raises(RuntimeError, match="Embedder mismatch"):
        other.search("revenue")
