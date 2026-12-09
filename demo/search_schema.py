"""Definitions for a JSON Blob indexer with integrated vectorization."""

# Input: storage and embedding model details.
# Output: Search configuration; this module does not call Azure.

from urllib.parse import urlsplit

INDEX = "archive-records"
SOURCE = "archive-records-source"
SKILLSET = "archive-records-skillset"
INDEXER = "archive-records-indexer"
SEMANTIC_CONFIGURATION = "archive-records-semantic"


def semantic_settings() -> dict:
    """Choose fields for semantic reranking after Search retrieves candidates.

    Input: none.
    Output: the fields Search should prioritize when reranking results.
    This field priority is separate from defining fields or finding keyword and
    vector matches.
    """
    return {
        "defaultConfiguration": SEMANTIC_CONFIGURATION,
        "configurations": [{
            "name": SEMANTIC_CONFIGURATION,
            "prioritizedFields": {
                "titleField": {"fieldName": "title"},
                "prioritizedContentFields": [{"fieldName": "content"}],
                "prioritizedKeywordsFields": [{"fieldName": "vendorName"}, {"fieldName": "invoiceNumber"}],
            },
        }],
    }


def definitions(storage_resource_id: str, model_endpoint: str, deployment: str) -> dict:
    """Describe the index, Blob data source, embedding skill and indexer.

    Input: storage resource ID, model endpoint, and deployment name.
    Output: definitions for the index, data source, skillset, and indexer.
    The caller sends them to Azure; this function only builds them.
    """
    if not storage_resource_id.startswith("/subscriptions/") or "/providers/Microsoft.Storage/storageAccounts/" not in storage_resource_id:
        raise ValueError("A Storage ARM resource ID is required")
    endpoint = urlsplit(model_endpoint)
    supported_domains = (".openai.azure.com", ".services.ai.azure.com", ".cognitiveservices.azure.com")
    if (endpoint.scheme != "https" or not endpoint.hostname
            or not endpoint.hostname.endswith(supported_domains)
            or endpoint.username or endpoint.password or endpoint.port
            or endpoint.path not in ("", "/") or endpoint.query or endpoint.fragment or not deployment):
        raise ValueError("A supported Foundry HTTPS endpoint and embedding deployment are required")
    text = lambda name, **kwargs: {"name": name, "type": "Edm.String", **kwargs}
    # Field options determine what can be searched, filtered or returned.
    # The vector stores a numerical representation of content, not visible text.
    fields = [
        text("recordId", key=True, filterable=True, retrievable=True),
        text("invoiceNumber", searchable=True, filterable=True, sortable=True, retrievable=True),
        text("vendorName", searchable=True, filterable=True, facetable=True, sortable=True, retrievable=True),
        {"name": "recordDate", "type": "Edm.DateTimeOffset", "filterable": True, "sortable": True, "retrievable": True},
        text("documentType", filterable=True, facetable=True, retrievable=True),
        text("title", searchable=True, retrievable=True),
        text("content", searchable=True, retrievable=True),
        text("sourceReference", retrievable=True),
        text("attachmentReference", retrievable=True),
        {"name": "contentVector", "type": "Collection(Edm.Single)", "searchable": True,
         "retrievable": False, "dimensions": 1536, "vectorSearchProfile": "archive-vector-profile"},
    ]
    # The indexing skill and query vectorizer use the same embedding deployment;
    # its output dimensions must match the vector field.
    model = {"resourceUri": model_endpoint.rstrip("/"), "deploymentId": deployment, "modelName": "text-embedding-3-small"}
    index = {
        "name": INDEX,
        "fields": fields,
        "semantic": semantic_settings(),
        "vectorSearch": {
            "algorithms": [{"name": "archive-hnsw", "kind": "hnsw", "hnswParameters": {"metric": "cosine"}}],
            "profiles": [{"name": "archive-vector-profile", "algorithm": "archive-hnsw", "vectorizer": "archive-vectorizer"}],
            "vectorizers": [{"name": "archive-vectorizer", "kind": "azureOpenAI", "azureOpenAIParameters": model}],
        },
    }
    # The indexer reads prepared JSON, not the original XML or linked files.
    data_source = {
        "name": SOURCE, "type": "azureblob",
        "credentials": {"connectionString": f"ResourceId={storage_resource_id}/;"},
        "container": {"name": "archive-index-ready"},
    }
    skillset = {
        "name": SKILLSET,
        "skills": [{
            "@odata.type": "#Microsoft.Skills.Text.AzureOpenAIEmbeddingSkill",
            "name": "record-content-embedding", "context": "/document",
            **model, "dimensions": 1536,
            "inputs": [{"name": "text", "source": "/document/content"}],
            "outputs": [{"name": "embedding"}],
        }],
    }
    # The indexer connects the source, skill and index. Its daily schedule polls
    # prepared blobs; it does not prepare or upload XML from the laptop.
    indexer = {
        "name": INDEXER, "dataSourceName": SOURCE, "targetIndexName": INDEX, "skillsetName": SKILLSET,
        "schedule": {"interval": "P1D"},
        "parameters": {"configuration": {"parsingMode": "json", "indexedFileNameExtensions": ".json"}},
        "fieldMappings": [{"sourceFieldName": "/recordId", "targetFieldName": "recordId"}],
        "outputFieldMappings": [{"sourceFieldName": "/document/embedding/*", "targetFieldName": "contentVector"}],
    }
    return {"indexes": index, "datasources": data_source, "skillsets": skillset, "indexers": indexer}
