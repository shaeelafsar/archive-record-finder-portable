import copy

import pytest

from demo.configure_search import setup, update_search_settings
from support.azure_context import AzureContext, AzureContextError, trusted_endpoint
from support.azure_http import send


@pytest.mark.parametrize("endpoint", [
    "https://evil.example/redirect",
    "http://demo.blob.core.windows.net",
    "https://demo.blob.core.windows.net.evil.example",
    "https://user:pass@demo.blob.core.windows.net",
    "https://demo.blob.core.windows.net/path",
    "https://demo.blob.core.windows.net:0",
    "https://demo.blob.core.windows.net:",
    "https://demo.blob.core.windows.net:invalid",
])
def test_untrusted_or_malformed_endpoints_are_rejected(endpoint):
    with pytest.raises(AzureContextError):
        trusted_endpoint(endpoint, ".blob.core.windows.net")


def test_storage_endpoint_is_normalized():
    assert trusted_endpoint("https://demo.blob.core.windows.net/", ".blob.core.windows.net") == "https://demo.blob.core.windows.net"


def test_context_rejects_mismatched_cli_identity_before_requests(monkeypatch):
    subscription = "11111111-1111-1111-1111-111111111111"
    tenant = "22222222-2222-2222-2222-222222222222"
    monkeypatch.setattr("support.azure_context.shutil.which", lambda name: "az.cmd")
    for key, value in {
        "AZURE_SUBSCRIPTION_ID": subscription, "AZURE_TENANT_ID": tenant,
        "AZURE_EXPECTED_ACCOUNT": "owner@example.test", "AZURE_ENV_NAME": "demo-env",
        "AZURE_RESOURCE_GROUP": "demo-group",
        "AZURE_SEARCH_SERVICE_NAME": "demo-search", "AZURE_STORAGE_ACCOUNT_NAME": "demostorage",
        "AZURE_FOUNDRY_NAME": "demo-foundry", "AZURE_OPENAI_EMBEDDING_DEPLOYMENT": "demo-model",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(AzureContext, "_az", lambda self, *args: {
        "id": subscription, "tenantId": tenant, "state": "Enabled",
        "user": {"type": "user", "name": "other@example.test"}, "environmentName": "AzureCloud",
    })
    with pytest.raises(AzureContextError, match="does not match"):
        AzureContext()


@pytest.mark.parametrize("suffix,body,media_type", [
    ("txt", b"attachment", "text/plain; charset=utf-8"),
    ("pdf", b"%PDF-1.3\nfixture bytes", "application/pdf"),
])
def test_data_only_upload_does_not_change_search_definitions(monkeypatch, suffix, body, media_type):
    import demo.configure_search

    class Context:
        values = {}

        def endpoints(self):
            return ("https://demo.search.windows.net", "https://demo.blob.core.windows.net",
                    "https://demo.cognitiveservices.azure.com", "storage-id")

        def token(self, resource):
            assert resource == "https://storage.azure.com/"
            return "mock-token"

    record = {"recordId": "INV-1", "sourceReference": "records/INV-1.xml",
              "attachmentReference": f"attachments/INV-1.{suffix}"}
    monkeypatch.setattr(demo.configure_search, "validate_resources", lambda context, endpoints: None)
    monkeypatch.setattr("demo.configure_search.normalize_archive", lambda path: [(record, b"xml", body)])
    calls = []
    monkeypatch.setattr("demo.configure_search.send", lambda method, url, **kwargs: calls.append((method, url, kwargs)))
    setup(Context(), data_only=True)
    assert len(calls) == 3
    assert all(method == "PUT" and url.startswith("https://demo.blob.core.windows.net/") for method, url, _ in calls)
    assert calls[0][2]["headers"]["Content-Type"] == "application/xml"
    assert calls[1][2]["headers"]["Content-Type"] == media_type
    assert calls[1][2]["data"] == body
    assert calls[2][2]["headers"]["Content-Type"] == "application/json"


def test_request_rejects_redirect_without_forwarding_token(monkeypatch):
    class Redirect:
        status_code = 302
        text = "redirect"

    def request(*args, **kwargs):
        assert kwargs["allow_redirects"] is False
        return Redirect()

    monkeypatch.setattr("support.azure_http.requests.request", request)
    with pytest.raises(RuntimeError, match="HTTP 302"):
        send("PUT", "https://demo.search.windows.net/indexes/example", token="not-a-secret", expected=(200, 201))


def test_settings_update_preserves_existing_definitions_and_uses_etags(monkeypatch):
    from types import SimpleNamespace

    class Context:
        def endpoints(self):
            return ("https://demo.search.windows.net", "", "", "")

        def token(self, resource):
            assert resource == "https://search.azure.com/"
            return "mock-token"

    existing = {
        "indexes": {"@odata.etag": '"index-etag"', "fields": [{"name": "existing"}],
                    "semantic": {"configurations": [{"name": "another-configuration"}]},
                    "vectorSearch": {"profiles": ["preserved"]}},
        "indexers": {"@odata.etag": '"indexer-etag"', "parameters": {"configuration": {"parsingMode": "json"}},
                     "schedule": {"interval": "PT1H", "startTime": "2026-12-01T12:00:00Z"},
                     "dataSourceName": "existing-source"},
    }
    writes = []

    def request(method, url, **kwargs):
        kind = url.split("/")[3]
        assert kind in existing
        if method == "PUT":
            assert kwargs["headers"]["If-Match"] == existing[kind]["@odata.etag"]
            writes.append(kind)
            existing[kind] = {**copy.deepcopy(kwargs["json"]), "@odata.etag": '"updated"'}
        return SimpleNamespace(json=lambda: copy.deepcopy(existing[kind]))

    monkeypatch.setattr("demo.configure_search.send", request)
    update_search_settings(Context())
    assert writes == ["indexes", "indexers"]
    assert existing["indexes"]["fields"] == [{"name": "existing"}]
    assert existing["indexes"]["vectorSearch"] == {"profiles": ["preserved"]}
    assert existing["indexes"]["semantic"]["configurations"][0]["name"] == "another-configuration"
    assert existing["indexers"]["parameters"]["configuration"]["parsingMode"] == "json"
    assert existing["indexers"]["schedule"] == {"interval": "P1D", "startTime": "2026-12-01T12:00:00Z"}
    writes.clear()
    update_search_settings(Context())
    assert writes == []


def test_settings_update_refuses_missing_etag(monkeypatch):
    from types import SimpleNamespace

    context = SimpleNamespace(endpoints=lambda: ("https://demo.search.windows.net", "", "", ""),
                              token=lambda resource: "mock-token")
    monkeypatch.setattr("demo.configure_search.send", lambda *args, **kwargs: SimpleNamespace(json=lambda: {}))
    with pytest.raises(RuntimeError, match="missing ETag"):
        update_search_settings(context)
