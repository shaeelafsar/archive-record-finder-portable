import pytest

from demo.search_schema import definitions


def test_indexer_connects_json_source_to_vector_field():
    result = definitions(
        "/subscriptions/example/resourceGroups/demo/providers/Microsoft.Storage/storageAccounts/demo",
        "https://demo.services.ai.azure.com",
        "archive-search-embeddings",
    )
    index = result["indexes"]
    fields = {field["name"]: field for field in index["fields"]}
    assert fields["recordDate"]["type"] == "Edm.DateTimeOffset"
    assert fields["recordDate"]["filterable"]
    assert not fields["recordDate"].get("searchable", False)
    assert fields["content"]["searchable"]
    assert fields["contentVector"]["dimensions"] == result["skillsets"]["skills"][0]["dimensions"]
    assert fields["contentVector"]["dimensions"] == 1536
    assert result["indexers"]["outputFieldMappings"][0]["targetFieldName"] == "contentVector"
    assert result["indexers"]["fieldMappings"] == [{"sourceFieldName": "/recordId", "targetFieldName": "recordId"}]
    assert result["indexers"]["parameters"]["configuration"]["parsingMode"] == "json"
    assert "AccountKey" not in result["datasources"]["credentials"]["connectionString"]
    vectorizer = index["vectorSearch"]["vectorizers"][0]["azureOpenAIParameters"]
    assert vectorizer["deploymentId"] == result["skillsets"]["skills"][0]["deploymentId"]
    assert vectorizer["modelName"] == result["skillsets"]["skills"][0]["modelName"] == "text-embedding-3-small"
    assert "apiKey" not in vectorizer
    assert "apiKey" not in result["skillsets"]["skills"][0]
    assert result["indexers"]["schedule"]["interval"] == "P1D"
    configuration = index["semantic"]["configurations"][0]
    assert configuration["name"] == index["semantic"]["defaultConfiguration"]
    prioritized = configuration["prioritizedFields"]
    names = [prioritized["titleField"]["fieldName"]]
    names += [item["fieldName"] for item in prioritized["prioritizedContentFields"]]
    names += [item["fieldName"] for item in prioritized["prioritizedKeywordsFields"]]
    assert all(fields[name]["searchable"] and fields[name]["retrievable"] for name in names)


def test_schema_requires_a_storage_resource_id_and_model_endpoint():
    with pytest.raises(ValueError):
        definitions("not-a-resource-id", "https://example.com", "model")
    with pytest.raises(ValueError):
        definitions("/subscriptions/x/providers/Microsoft.Storage/storageAccounts/y", "http://example.com", "model")


@pytest.mark.parametrize("endpoint", [
    "https://demo.openai.azure.com.attacker.test",
    "https://user:password@demo.openai.azure.com",
    "https://demo.openai.azure.com:8443",
    "https://demo.openai.azure.com/path",
    "https://demo.openai.azure.com?redirect=other",
    "https://demo.openai.azure.com#fragment",
])
def test_embedding_endpoint_rejects_redirect_and_credential_components(endpoint):
    with pytest.raises(ValueError):
        definitions("/subscriptions/example/providers/Microsoft.Storage/storageAccounts/demo", endpoint, "model")
