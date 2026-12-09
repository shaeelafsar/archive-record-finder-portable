import pytest

from app.query import SEMANTIC_RELEVANCE_FLOOR, allowed_blob_path, build_query, prepare_results


def test_hybrid_and_keyword_share_filters_and_quote_literals():
    search = {"text": "leaking pump seal", "vendorName": "O'Brien", "fromDate": "2019-01-01", "toDate": "2019-12-31"}
    keyword = build_query({**search, "mode": "keyword"})
    hybrid = build_query({**search, "mode": "hybrid"})
    assert keyword["filter"] == hybrid["filter"]
    assert "vendorName eq 'O''Brien'" in keyword["filter"]
    assert "recordDate lt 2020-01-01T00:00:00Z" in keyword["filter"]
    assert hybrid["vectorQueries"][0]["text"] == keyword["search"]
    assert "vectorQueries" not in keyword
    assert hybrid["vectorQueries"][0]["k"] == 50
    assert hybrid["queryType"] == "semantic"
    assert hybrid["semanticConfiguration"] == "archive-records-semantic"
    assert "queryType" not in keyword
    assert "queryType" not in build_query({"invoiceNumber": "INV-1001"})


@pytest.mark.parametrize("search_request", [
    {"mode": "hybrid"},
    {"mode": "other"},
    {"fromDate": "2019-02-29"},
    {"fromDate": "2022-01-01", "toDate": "2021-12-31"},
    {"text": "a" * 501},
])
def test_invalid_queries_fail(search_request):
    with pytest.raises(ValueError):
        build_query(search_request)


@pytest.mark.parametrize("path,allowed", [
    ("records/INV-1001.xml", True),
    ("attachments/INV-1001.txt", True),
    ("attachments/INV-1001.pdf", True),
    ("records/INV-1001.pdf", False),
    ("attachments/../INV-1001.pdf", False),
    (r"attachments\INV-1001.pdf", False),
    ("attachments/INV-1001.pdf.exe", False),
    ("attachments/INV-1001.pdf?x=1", False),
    ("attachments/INV-1001.PDF", False),
    ("records/../../secret.xml", False),
    ("attachments/INV-1.txt?x=1", False),
    ("https://attacker.example/file", False),
    ("records/foo.txt", False),
])
def test_blob_references_are_constrained(path, allowed):
    assert allowed_blob_path(path) is allowed


def test_relevance_floor_uses_semantic_not_rrf_score_and_preserves_service_order():
    records = [
        {"recordId": "relevant", "@search.score": 0.01, "@search.rerankerScore": 3.0},
        {"recordId": "boundary", "@search.score": 0.001, "@search.rerankerScore": SEMANTIC_RELEVANCE_FLOOR},
        {"recordId": "weak", "@search.score": 100, "@search.rerankerScore": SEMANTIC_RELEVANCE_FLOOR - 0.001},
    ]
    payload = {"value": records, "@odata.count": 8}
    result = prepare_results(payload, "hybrid")
    assert [record["recordId"] for record in result["value"]] == ["relevant", "boundary"]
    assert result["_demo"]["candidateCount"] == 3
    assert result["_demo"]["omittedLowRelevance"] == 1
    assert len(payload["value"]) == 3
    assert prepare_results(payload, "keyword")["value"] == records


@pytest.mark.parametrize("score", [None, "2.5", True, float("nan"), float("inf"), -0.1, 4.1])
def test_missing_or_invalid_semantic_scores_are_errors(score):
    with pytest.raises(ValueError, match="valid scores"):
        prepare_results({"value": [{"@search.rerankerScore": score}]}, "hybrid")


def test_partial_semantic_response_is_not_a_keyword_fallback():
    with pytest.raises(ValueError, match="partial"):
        prepare_results({"value": [], "@search.semanticPartialResponseReason": "CapacityOverloaded"}, "hybrid")
