import copy
from types import SimpleNamespace

import pytest

from demo import configure_search


@pytest.fixture
def context():
    return SimpleNamespace(
        values={"AZURE_OPENAI_EMBEDDING_DEPLOYMENT": "archive-embeddings",
                "AZURE_SEARCH_SERVICE_NAME": "demo", "AZURE_FOUNDRY_NAME": "demo"},
        endpoints=lambda: (
            "https://demo.search.windows.net", "https://demo.blob.core.windows.net",
            "https://demo.cognitiveservices.azure.com",
            "/subscriptions/example/resourceGroups/demo/providers/Microsoft.Storage/storageAccounts/demo",
        ),
        token=lambda resource: "test-token",
    )


@pytest.fixture
def calls(monkeypatch):
    observed = []
    monkeypatch.setattr(configure_search, "validate_resources", lambda *args: None)
    monkeypatch.setattr(configure_search, "normalize_archive", lambda path: [
        ({"recordId": "INV-1001", "sourceReference": "records/INV-1001.xml",
          "attachmentReference": "attachments/INV-1001.pdf"}, b"<record/>", b"%PDF-")
    ])
    return observed


def respond(status, body=None, headers=None):
    return SimpleNamespace(status_code=status, headers=headers or {}, json=lambda: body or {})


@pytest.mark.parametrize("collision", ["indexes", "datasources", "skillsets", "indexers"])
def test_setup_refuses_any_existing_definition_before_writes(context, calls, monkeypatch, collision):
    def send(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return respond(200, {"@odata.etag": '"observed"'}) if f"/{collision}/" in url else respond(404)

    monkeypatch.setattr(configure_search, "send", send)
    with pytest.raises(RuntimeError, match="replace"):
        configure_search.setup(context)
    assert all(method == "GET" for method, _, _ in calls)
    assert len(calls) == 4


@pytest.mark.parametrize("replace", [False, True])
def test_setup_creates_with_if_none_match_after_all_preflight_reads(context, calls, monkeypatch, replace):
    def send(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return respond(404 if method == "GET" else 202 if method == "POST" else 201)

    monkeypatch.setattr(configure_search, "send", send)
    configure_search.setup(context, replace_existing=replace)
    assert [call[0] for call in calls[:4]] == ["GET"] * 4
    writes = [(url, kw) for method, url, kw in calls if method == "PUT" and ".search." in url]
    assert len(writes) == 4
    assert all(kw["headers"]["If-None-Match"] == "*" for _, kw in writes)
    assert len([1 for method, url, _ in calls if method == "PUT" and ".blob." in url]) == 3
    assert calls[-1][0] == "POST" and "/indexers/archive-records-indexer/run?" in calls[-1][1]


@pytest.mark.parametrize("etag_source", ["body", "header"])
def test_replacement_uses_each_observed_etag(context, calls, monkeypatch, etag_source):
    expected = {}

    def send(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if method == "GET":
            etag = f'"version-{len(expected)}"'
            expected[url] = etag
            return respond(200, {"@odata.etag": etag} if etag_source == "body" else {},
                           {"ETag": etag} if etag_source == "header" else {})
        return respond(202 if method == "POST" else 201)

    monkeypatch.setattr(configure_search, "send", send)
    configure_search.setup(context, replace_existing=True)
    for method, url, kwargs in calls:
        if method == "PUT" and ".search." in url:
            assert kwargs["headers"]["If-Match"] == expected[url]
            assert "If-None-Match" not in kwargs["headers"]


@pytest.mark.parametrize("etag", [None, "", "*"])
def test_missing_etag_refuses_replacement_before_any_writes(context, calls, monkeypatch, etag):
    def send(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return respond(200, {"@odata.etag": etag})

    monkeypatch.setattr(configure_search, "send", send)
    with pytest.raises(RuntimeError, match="ETag"):
        configure_search.setup(context, replace_existing=True)
    assert all(method == "GET" for method, _, _ in calls)


def test_mixed_existing_and_new_definitions_get_distinct_conditions(context, calls, monkeypatch):
    def send(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if method == "GET":
            return respond(200, {"@odata.etag": '"observed"'}) if "/indexes/" in url else respond(404)
        return respond(202 if method == "POST" else 201)

    monkeypatch.setattr(configure_search, "send", send)
    configure_search.setup(context, replace_existing=True)
    for method, url, kwargs in calls:
        if method == "PUT" and ".search." in url:
            assert kwargs["headers"] == (
                {"If-Match": '"observed"'} if "/indexes/" in url else {"If-None-Match": "*"}
            )


def test_concurrent_definition_change_does_not_upload_blobs(context, calls, monkeypatch):
    def send(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if method == "GET":
            return respond(200, {"@odata.etag": '"observed"'})
        assert kwargs["headers"]["If-Match"] == '"observed"'
        raise RuntimeError("HTTP 412: definition changed concurrently")

    monkeypatch.setattr(configure_search, "send", send)
    with pytest.raises(RuntimeError, match="412"):
        configure_search.setup(context, replace_existing=True)
    assert not any(".blob." in url for _, url, _ in calls)


def test_upload_only_never_reads_or_changes_search_definitions(context, calls, monkeypatch):
    def send(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return respond(201)

    monkeypatch.setattr(configure_search, "send", send)
    configure_search.setup(context, data_only=True)
    assert len(calls) == 3
    assert all(method == "PUT" and ".blob." in url for method, url, _ in calls)


def test_failed_preflight_never_writes_data(context, calls, monkeypatch):
    def send(method, url, **kwargs):
        calls.append((method, url, kwargs))
        raise RuntimeError("HTTP 403")

    monkeypatch.setattr(configure_search, "send", send)
    with pytest.raises(RuntimeError, match="403"):
        configure_search.setup(context)
    assert all(method == "GET" for method, _, _ in calls)


@pytest.fixture
def compatible_resources():
    return {
        "search": {
            "sku": {"name": "basic"},
            "identity": {"type": "SystemAssigned", "principalId": "example-identity"},
            "properties": {"disableLocalAuth": True, "publicNetworkAccess": "Enabled", "semanticSearch": "free"},
        },
        "storage": {"properties": {
            "allowBlobPublicAccess": False, "allowSharedKeyAccess": False,
            "supportsHttpsTrafficOnly": True, "minimumTlsVersion": "TLS1_2",
            "publicNetworkAccess": "Enabled", "networkAcls": {"defaultAction": "Allow"},
        }},
        "model": {"kind": "AIServices", "properties": {
            "disableLocalAuth": True, "publicNetworkAccess": "Enabled",
            "networkAcls": {"defaultAction": "Allow"},
        }},
        "deployment": {"properties": {"model": {"format": "OpenAI", "name": "text-embedding-3-small"}}},
        "container": {"properties": {"publicAccess": "None"}},
    }


def install_resource_reads(monkeypatch, resources):
    calls = []

    def send(method, url, **kwargs):
        calls.append((method, url))
        assert method == "GET"
        assert url.startswith("https://management.azure.com/")
        resource_id = url.removeprefix("https://management.azure.com").split("?")[0]
        if "/containers/" in resource_id:
            kind = "container"
        elif "/deployments/" in resource_id:
            kind = "deployment"
        elif "/Microsoft.Search/" in resource_id:
            kind = "search"
        elif "/Microsoft.Storage/" in resource_id:
            kind = "storage"
        else:
            kind = "model"
        return respond(200, {"id": resource_id, **copy.deepcopy(resources[kind])})

    monkeypatch.setattr(configure_search, "send", send)
    return calls


@pytest.mark.parametrize("semantic_plan", ["free", "standard"])
def test_compatible_existing_resources_are_read_not_modified(
        context, compatible_resources, monkeypatch, semantic_plan):
    compatible_resources["search"]["properties"]["semanticSearch"] = semantic_plan
    calls = install_resource_reads(monkeypatch, compatible_resources)
    configure_search.validate_resources(context, context.endpoints())
    assert len(calls) == 6
    assert sum("/containers/" in url for _, url in calls) == 2


@pytest.mark.parametrize("kind,section,key,value,message", [
    ("search", "properties", "disableLocalAuth", False, "Entra"),
    ("model", "properties", "disableLocalAuth", False, "Entra"),
    ("storage", "properties", "allowSharedKeyAccess", True, "shared-key"),
    ("storage", "properties", "allowBlobPublicAccess", True, "anonymous"),
    ("storage", "properties", "supportsHttpsTrafficOnly", False, "HTTPS"),
    ("storage", "properties", "minimumTlsVersion", "TLS1_0", "TLS"),
    ("storage", "properties", "publicNetworkAccess", "Disabled", "public network"),
    ("search", "properties", "semanticSearch", "disabled", "semantic"),
    ("search", "identity", "principalId", "", "managed identity"),
    ("search", "sku", "name", "free", "Basic"),
    ("container", "properties", "publicAccess", "Blob", "private"),
])
def test_incompatible_resource_settings_fail_without_mutation(
        context, compatible_resources, monkeypatch, kind, section, key, value, message):
    compatible_resources[kind][section][key] = value
    calls = install_resource_reads(monkeypatch, compatible_resources)
    with pytest.raises(RuntimeError, match=message):
        configure_search.validate_resources(context, context.endpoints())
    assert all(method == "GET" for method, _ in calls)


def test_wrong_embedding_model_fails_before_upload(context, compatible_resources, monkeypatch):
    compatible_resources["deployment"]["properties"]["model"]["name"] = "text-embedding-3-large"
    calls = install_resource_reads(monkeypatch, compatible_resources)
    with pytest.raises(RuntimeError, match="text-embedding-3-small"):
        configure_search.validate_resources(context, context.endpoints())
    assert all(method == "GET" for method, _ in calls)


def test_compatibility_reads_reject_wrong_resource_id(context, compatible_resources, monkeypatch):
    monkeypatch.setattr(configure_search, "send", lambda *args, **kwargs: respond(
        200, {"id": "/subscriptions/other", **compatible_resources["search"]}))
    with pytest.raises(RuntimeError, match="unexpected resource ID"):
        configure_search.validate_resources(context, context.endpoints())


def test_setup_stops_when_compatibility_preflight_fails(context, calls, monkeypatch):
    def incompatible(*args):
        raise RuntimeError("Incompatible demo resources")

    monkeypatch.setattr(configure_search, "validate_resources", incompatible)
    monkeypatch.setattr(configure_search, "send", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(RuntimeError, match="Incompatible"):
        configure_search.setup(context)
    assert calls == []


def test_indexer_run_waits_for_creation_run_then_requests_refresh(monkeypatch):
    statuses = iter([409, 202])
    sleeps = []
    monkeypatch.setattr(configure_search, "send", lambda *args, **kwargs: respond(next(statuses)))
    monkeypatch.setattr(configure_search.time, "sleep", sleeps.append)
    configure_search.run_indexer("https://demo.search.windows.net", "test-token")
    assert sleeps == [5]


def test_busy_indexer_run_has_a_bounded_wait_and_actionable_error(monkeypatch):
    sleeps = []
    monkeypatch.setattr(configure_search, "send", lambda *args, **kwargs: respond(409))
    monkeypatch.setattr(configure_search.time, "sleep", sleeps.append)
    with pytest.raises(RuntimeError, match="manual run"):
        configure_search.run_indexer("https://demo.search.windows.net", "test-token")
    assert len(sleeps) == 12
