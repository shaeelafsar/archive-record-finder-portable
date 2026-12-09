import json
from types import SimpleNamespace

import pytest

from support.azure_context import AzureContext, AzureContextError
from support.start_demo import load_configuration


def test_loads_explicit_configuration(configuration_file, configuration_values):
    assert load_configuration(configuration_file) == configuration_values


@pytest.mark.parametrize("mutation,message", [
    (lambda values: values.pop("AZURE_TENANT_ID"), "Missing"),
    (lambda values: values.update(UNRECOGNIZED="value"), "Unknown"),
    (lambda values: values.update(AZURE_TENANT_ID=""), "nonempty string"),
    (lambda values: values.update(AZURE_TENANT_ID=None), "nonempty string"),
    (lambda values: values.update(AZURE_TENANT_ID=123), "nonempty string"),
    (lambda values: values.update(AZURE_TENANT_ID="invalid"), "GUID"),
    (lambda values: values.update(AZURE_STORAGE_ACCOUNT_NAME="../other"), "resource name"),
    (lambda values: values.update(AZURE_OPENAI_EMBEDDING_DEPLOYMENT="other?api-key=x"), "deployment"),
])
def test_invalid_configuration_is_rejected(configuration_file, configuration_values, mutation, message):
    mutation(configuration_values)
    configuration_file.write_text(json.dumps(configuration_values), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_configuration(configuration_file)


@pytest.mark.parametrize("content", ['[]', 'null', '"string"', '{"broken"', '{"AZURE_ENV_NAME":"a","AZURE_ENV_NAME":"b"}'])
def test_malformed_nonobject_and_duplicate_json_are_rejected(configuration_file, content):
    configuration_file.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_configuration(configuration_file)


def test_missing_file_does_not_fall_back_to_environment(configuration_file, configuration_values, monkeypatch):
    for key, value in configuration_values.items():
        monkeypatch.setenv(key, value)
    configuration_file.unlink()
    with pytest.raises(ValueError, match="read configuration"):
        load_configuration(configuration_file)


def test_missing_setting_does_not_fall_back_to_environment(configuration_file, configuration_values, monkeypatch):
    monkeypatch.setenv("AZURE_TENANT_ID", configuration_values.pop("AZURE_TENANT_ID"))
    configuration_file.write_text(json.dumps(configuration_values), encoding="utf-8")
    with pytest.raises(ValueError, match="Missing.*AZURE_TENANT_ID"):
        load_configuration(configuration_file)


def test_context_requires_explicit_environment_before_cli(monkeypatch):
    from support.start_demo import REQUIRED_VALUES

    for key in REQUIRED_VALUES:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr("support.azure_context.shutil.which", lambda name: pytest.fail("CLI lookup"))
    with pytest.raises(AzureContextError, match="Missing"):
        AzureContext()


@pytest.fixture
def configured_context(configuration_values):
    context = AzureContext.__new__(AzureContext)
    context.values = configuration_values
    return context


@pytest.fixture
def arm_resources():
    return {
        "demo-search": {"name": "demo-search"},
        "demostorage": {"name": "demostorage", "properties": {
            "primaryEndpoints": {"blob": "https://demostorage.blob.core.windows.net/"}}},
        "demo-foundry": {"name": "demo-foundry", "properties": {
            "endpoint": "https://demo-foundry.cognitiveservices.azure.com/"}},
    }


def test_context_uses_only_process_values_without_home_discovery(monkeypatch, configuration_values):
    for key, value in configuration_values.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr("pathlib.Path.home", lambda: pytest.fail("Home discovery"))
    monkeypatch.setattr("support.azure_context.shutil.which", lambda name: "az")
    checked = []
    monkeypatch.setattr(AzureContext, "verify_identity", lambda self: checked.append(self.values))
    context = AzureContext()
    assert context.values == configuration_values
    assert checked == [configuration_values]


@pytest.mark.parametrize("suffix", [".cognitiveservices.azure.com", ".openai.azure.com", ".services.ai.azure.com"])
def test_explicit_untagged_resources_and_endpoints(configured_context, arm_resources, suffix):
    arm_resources["demo-foundry"]["properties"]["endpoint"] = "https://demo-foundry" + suffix + "/"
    configured_context.arm_resource = lambda resource_id, version: arm_resources[resource_id.rsplit("/", 1)[1]]
    search, blob, model, storage_id = configured_context.endpoints()
    assert (search, blob, model) == (
        "https://demo-search.search.windows.net", "https://demostorage.blob.core.windows.net",
        "https://demo-foundry" + suffix,
    )
    assert storage_id == configured_context.resource_id("Microsoft.Storage", "storageAccounts", "demostorage")


@pytest.mark.parametrize("resource", ["demo-search", "demostorage", "demo-foundry"])
def test_returned_resource_names_must_match(configured_context, arm_resources, resource):
    arm_resources[resource]["name"] = "different-resource"
    configured_context.arm_resource = lambda resource_id, version: arm_resources[resource_id.rsplit("/", 1)[1]]
    with pytest.raises(AzureContextError, match="resource name"):
        configured_context.endpoints()


@pytest.mark.parametrize("resource,endpoint", [
    ("demostorage", "https://different.blob.core.windows.net"),
    ("demo-foundry", "https://different.cognitiveservices.azure.com"),
    ("demo-foundry", "https://child.demo-foundry.cognitiveservices.azure.com"),
    ("demo-foundry", "https://demo-foundry.openai.azure.com.evil.example"),
    ("demo-foundry", "https://demo-foundry.openai.azure.com:443"),
    ("demo-foundry", "http://demo-foundry.cognitiveservices.azure.com"),
])
def test_endpoints_must_match_configured_names(configured_context, arm_resources, resource, endpoint):
    properties = arm_resources[resource]["properties"]
    if resource == "demostorage":
        properties["primaryEndpoints"]["blob"] = endpoint
    else:
        properties["endpoint"] = endpoint
    configured_context.arm_resource = lambda resource_id, version: arm_resources[resource_id.rsplit("/", 1)[1]]
    with pytest.raises(AzureContextError):
        configured_context.endpoints()


@pytest.mark.parametrize("field,value", [
    ("id", "33333333-3333-3333-3333-333333333333"),
    ("tenantId", "33333333-3333-3333-3333-333333333333"),
    ("state", "Disabled"), ("environmentName", "OtherCloud"),
    ("user", {"type": "servicePrincipal", "name": "presenter@example.test"}),
    ("user", {"type": "user", "name": "different@example.test"}),
])
def test_identity_mismatches_rejected(configured_context, monkeypatch, field, value):
    account = {
        "id": configured_context.values["AZURE_SUBSCRIPTION_ID"],
        "tenantId": configured_context.values["AZURE_TENANT_ID"],
        "state": "Enabled", "environmentName": "AzureCloud",
        "user": {"type": "user", "name": configured_context.values["AZURE_EXPECTED_ACCOUNT"]},
    }
    account[field] = value
    monkeypatch.setattr(configured_context, "_az", lambda *args: account)
    with pytest.raises(AzureContextError, match="does not match"):
        configured_context.verify_identity()


def test_each_token_rechecks_identity_and_explicit_subscription(configured_context, monkeypatch):
    checks, calls = [], []
    configured_context.verify_identity = lambda: checks.append("identity")

    def cli(*args):
        calls.append(args)
        assert checks == ["identity"] * len(calls)
        return {"tenant": configured_context.values["AZURE_TENANT_ID"], "accessToken": "mock-token"}

    monkeypatch.setattr(configured_context, "_az", cli)
    for _ in range(2):
        assert configured_context.token("https://search.azure.com/") == "mock-token"
    assert all(("--subscription", configured_context.values["AZURE_SUBSCRIPTION_ID"]) ==
               call[2:4] for call in calls)


@pytest.mark.parametrize("token", [
    {"tenant": "33333333-3333-3333-3333-333333333333", "accessToken": "mock-token"},
    {"tenant": "22222222-2222-2222-2222-222222222222"},
])
def test_invalid_token_rejected(configured_context, monkeypatch, token):
    configured_context.verify_identity = lambda: None
    monkeypatch.setattr(configured_context, "_az", lambda *args: token)
    with pytest.raises(AzureContextError):
        configured_context.token("https://storage.azure.com/")


def test_unexpected_token_audience_rejected_before_cli(configured_context):
    configured_context.verify_identity = lambda: pytest.fail("Unexpected token audience reached CLI")
    with pytest.raises(AzureContextError, match="token resource"):
        configured_context.token("https://untrusted.example/")


@pytest.mark.parametrize("status,returned_id", [
    (302, "/unexpected"), (403, "/unexpected"), (200, "/unexpected"),
])
def test_arm_checks_resource_id_and_rejects_redirects(configured_context, monkeypatch, status, returned_id):
    configured_context.token = lambda resource: "mock-token"

    def request(url, **kwargs):
        assert kwargs["allow_redirects"] is False
        assert url.startswith("https://management.azure.com/subscriptions/")
        return SimpleNamespace(status_code=status, json=lambda: {"id": returned_id})

    monkeypatch.setattr("support.azure_context.requests.get", request)
    resource_id = configured_context.resource_id("Microsoft.Storage", "storageAccounts", "demostorage")
    with pytest.raises(AzureContextError):
        configured_context.arm_resource(resource_id, "2023-05-01")
