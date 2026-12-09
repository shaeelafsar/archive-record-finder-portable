"""Offline app scenarios; Azure responses are mocked, not live relevance proof."""

from app.query import prepare_results


def test_home_page_focuses_on_record_search(presenter_client):
    response = presenter_client.get("/")
    assert response.status_code == 200
    assert "Archive Record Finder" in response.text
    assert 'id="search-form"' in response.text
    assert 'id="results"' in response.text
    assert 'id="scope-heading"' not in response.text
    assert 'id="pilot-heading"' not in response.text
    assert "Open the private presenter link" not in response.text


def test_find_invoice_by_exact_number(presenter_client, monkeypatch):
    class SearchResponse:
        status_code = 200

        def json(self):
            return {"value": [{"recordId": "INV-1001"}]}

    def post(url, **kwargs):
        assert url == "https://demo.search.windows.net/indexes/archive-records/docs/search"
        assert kwargs["allow_redirects"] is False
        assert kwargs["headers"]["Authorization"] == "Bearer mock-token"
        assert kwargs["json"]["filter"] == "invoiceNumber eq 'INV-1001'"
        return SearchResponse()

    monkeypatch.setattr("app.main.requests.post", post)
    response = presenter_client.post("/api/search", json={"invoiceNumber": "INV-1001"},
                                     headers={"x-demo-capability": "private-capability"})
    assert response.status_code == 200
    assert response.json()["value"][0]["recordId"] == "INV-1001"


def test_all_weak_candidates_return_an_honest_empty_list():
    result = prepare_results({"value": [{"@search.rerankerScore": 0.5}]}, "hybrid")
    assert result["value"] == []
    assert result["_demo"]["candidateCount"] == result["_demo"]["omittedLowRelevance"] == 1
