import numpy as np

from backend.app.settings import Settings
from backend.retrieval.models import HashEmbedder, OverlapReranker, get_embedder, get_reranker, lexical_tokens
from backend.retrieval.search import Filters


def test_hash_embedder_is_deterministic_and_normalised():
    e = HashEmbedder(384)
    a, b = (
        e.embed_query("consolidated revenue from operations"),
        e.embed_documents(["consolidated revenue from operations"])[0],
    )
    assert np.allclose(a, b)
    assert abs(float(np.linalg.norm(a)) - 1.0) < 1e-5
    near = float(a @ e.embed_query("revenue from operations FY25"))
    far = float(a @ e.embed_query("board meetings and audit committee"))
    assert near > far


def test_lexical_tokens_stem_and_drop_stopwords():
    assert lexical_tokens("The borrowings of the company") == ["borrow", "company"]


def test_overlap_reranker_prefers_coverage():
    scores = OverlapReranker().score("net profit margin", ["net profit for the year", "board of directors"])
    assert scores[0] > scores[1]
    assert OverlapReranker().score("the of", ["x"]) == [0.0]


def test_filters_where():
    sql, params = Filters(
        tickers=("ACME",), fiscal_years=(2025,), doc_types=("annual_report",), corpora=("fixture",)
    ).where()
    assert "c.ticker = ANY" in sql and "c.corpus = ANY" in sql
    assert params == {
        "f_tickers": ["ACME"],
        "f_years": [2025],
        "f_doc_types": ["annual_report"],
        "f_corpora": ["fixture"],
    }
    assert Filters().where() == ("TRUE", {})


def test_factories():
    assert get_embedder(Settings(embedder="hash")).model_id == "hash-v1-384"
    assert get_reranker(Settings(reranker="none")) is None
    assert get_reranker(Settings(reranker="overlap")).name == "overlap"
