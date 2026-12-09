"""Local access controls and explicit service-error handling."""

import re

import pytest


@pytest.mark.parametrize("path,media_type", [
    ("attachments/INV-1001.pdf", "application/pdf"),
    ("attachments/INV-1002.txt", "text/plain; charset=utf-8"),
    ("records/INV-1001.xml", "text/plain; charset=utf-8"),
])
def test_file_download_preserves_bytes_and_media_type(presenter_client, mock_archive, path, media_type):
    from pathlib import Path
    from demo.normalize_archive import normalize_archive

    records = normalize_archive(Path(__file__).resolve().parents[2] / "data" / "synthetic-archive.xml")
    files = {reference: raw for document, source, attachment in records
             for reference, raw in [(document["sourceReference"], source),
                                    (document["attachmentReference"], attachment)]}
    response = presenter_client.get("/api/file", params={"path": path},
                                    headers={"x-demo-capability": "private-capability"})
    assert response.status_code == 200
    assert response.content == files[path]
    assert response.headers["Content-Type"] == media_type
    assert response.headers["Content-Disposition"] == "attachment"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert mock_archive.downloads == [path]


@pytest.mark.parametrize("path", [
    "attachments/../INV-1001.pdf", "records/INV-1001.pdf",
    "attachments/INV-1001.pdf.exe", "attachments/INV-1001.pdf?query=1",
])
def test_invalid_pdf_download_reference_never_requests_blob(presenter_client, monkeypatch, path):
    def unexpected(*args, **kwargs):
        pytest.fail("Invalid PDF path reached Blob")

    monkeypatch.setattr("app.main.requests.get", unexpected)
    response = presenter_client.get("/api/file", params={"path": path},
                                    headers={"x-demo-capability": "private-capability"})
    assert response.status_code == 400


@pytest.mark.parametrize("upstream_status,size,expected_status", [
    (200, 1024 * 1024 + 1, 413),
    (404, 0, 502),
    (302, 0, 502),
])
def test_pdf_download_keeps_size_and_error_controls(
    presenter_client, monkeypatch, upstream_status, size, expected_status
):
    from types import SimpleNamespace

    closed = []
    def download(*args, **kwargs):
        assert kwargs["allow_redirects"] is False
        return SimpleNamespace(
            status_code=upstream_status,
            iter_content=lambda chunk_size: iter([b"x" * size]),
            close=lambda: closed.append(True),
        )

    monkeypatch.setattr("app.main.requests.get", download)
    response = presenter_client.get("/api/file", params={"path": "attachments/INV-1001.pdf"},
                                    headers={"x-demo-capability": "private-capability"})
    assert response.status_code == expected_status
    assert closed == [True]


def test_search_redirect_is_not_followed(presenter_client, monkeypatch):
    from types import SimpleNamespace

    def search(*args, **kwargs):
        assert kwargs["allow_redirects"] is False
        return SimpleNamespace(status_code=302, text="redirect")

    monkeypatch.setattr("app.main.requests.post", search)
    response = presenter_client.post("/api/search", json={"text": "pump seal"},
                                     headers={"x-demo-capability": "private-capability"})
    assert response.status_code == 502


def test_normal_page_supplies_request_token_without_saved_session(presenter_client):
    response = presenter_client.get("/")
    token = re.search(r'<meta name="demo-session" content="([^"]+)">', response.text).group(1)
    assert token == "private-capability"
    assert "__DEMO_CAPABILITY__" not in response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert "Access-Control-Allow-Origin" not in response.headers
    for headers in ({"origin": "https://evil.example"}, {"host": "evil.example"}):
        rejected = presenter_client.get("/", headers=headers)
        assert rejected.status_code == 403
        assert token not in rejected.text


def test_api_requires_private_capability_and_rejects_external_origin(presenter_client):
    assert presenter_client.post("/api/search", json={}).status_code == 403
    assert presenter_client.post("/api/search", headers={"x-demo-capability": "wrong"}, json={}).status_code == 403
    assert presenter_client.post("/api/search", headers={"x-demo-capability": "private-capability", "origin": "https://evil.example"}, json={}).status_code == 403
    assert presenter_client.post("/api/search", headers={"x-demo-capability": "private-capability", "host": "evil.example"}, json={}).status_code == 403


def test_blob_path_traversal_is_rejected_before_cloud_request(presenter_client):
    response = presenter_client.get("/api/file", params={"path": "records/../../secret.xml"},
                                    headers={"x-demo-capability": "private-capability"})
    assert response.status_code == 400


def test_hybrid_fails_explicitly_when_semantic_scores_are_missing(presenter_client, monkeypatch):
    class SearchResponse:
        status_code = 200
        def json(self):
            return {"value": [{"recordId": "INV-1001", "@search.score": 0.03}]}

    monkeypatch.setattr("app.main.requests.post", lambda *args, **kwargs: SearchResponse())
    response = presenter_client.post("/api/search", json={"text": "pump seal", "mode": "hybrid"},
                                     headers={"x-demo-capability": "private-capability"})
    assert response.status_code == 502
    assert "valid scores" in response.json()["detail"]
