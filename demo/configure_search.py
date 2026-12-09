"""Upload the synthetic archive and configure its Azure AI Search indexer."""

# Input: sample archive, Azure connection, and setup mode.
# Output: uploaded files or updated Search settings, with status messages.

import argparse
import copy
import datetime
import json
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests

from demo.normalize_archive import normalize_archive
from demo.search_schema import INDEX, INDEXER, SEMANTIC_CONFIGURATION, definitions, semantic_settings
from support.azure_context import AzureContext, AzureContextError
from support.azure_http import SEARCH_API_VERSION, send


ROOT = Path(__file__).resolve().parents[1]


def validate_resources(context: AzureContext, endpoints: tuple):
    """Read compatibility/security prerequisites; never repair Azure resources.

    The resource owner must also grant the documented managed-identity roles.
    Reads cannot prove effective RBAC, regional quota or a successful indexer run.
    This demo supports public Azure endpoints, not sovereign clouds.
    """
    _, _, _, storage_id = endpoints
    group_id = storage_id.rsplit("/providers/", 1)[0]
    search_id = f"{group_id}/providers/Microsoft.Search/searchServices/{context.values['AZURE_SEARCH_SERVICE_NAME']}"
    model_id = f"{group_id}/providers/Microsoft.CognitiveServices/accounts/{context.values['AZURE_FOUNDRY_NAME']}"
    token = context.token("https://management.azure.com/")

    def read(resource_id, version):
        body = send("GET", f"https://management.azure.com{resource_id}?api-version={version}",
                    token=token, expected=(200,)).json()
        if body.get("id", "").lower() != resource_id.lower():
            raise RuntimeError("Compatibility read returned an unexpected resource ID")
        return body

    def require(condition, message):
        if not condition:
            raise RuntimeError(f"Incompatible demo resources: {message}. No automatic resource changes are made.")

    search = read(search_id, "2025-05-01")
    storage = read(storage_id, "2023-05-01")
    model = read(model_id, "2025-06-01")
    search_properties = search.get("properties") or {}
    storage_properties = storage.get("properties") or {}
    model_properties = model.get("properties") or {}
    require(search_properties.get("disableLocalAuth") is True
            and model_properties.get("disableLocalAuth") is True, "Search and model must be Entra-only")
    require(all(properties.get("publicNetworkAccess") == "Enabled"
                for properties in (search_properties, storage_properties, model_properties)),
            "Search, Blob and model public network access must already be enabled")
    require(search.get("sku", {}).get("name", "").lower() in
            ("basic", "standard", "standard2", "standard3", "storage_optimized_l1", "storage_optimized_l2"),
            "a dedicated Search Basic or higher service is required")
    identity = search.get("identity") or {}
    require("SystemAssigned" in [kind.strip() for kind in identity.get("type", "").split(",")]
            and bool(identity.get("principalId")), "Search needs a system-assigned managed identity")
    require(search_properties.get("semanticSearch") in ("free", "standard"),
            "semantic ranking must already be enabled with the free or standard plan")
    require(storage_properties.get("allowBlobPublicAccess") is False
            and storage_properties.get("allowSharedKeyAccess") is False
            and storage_properties.get("supportsHttpsTrafficOnly") is True
            and storage_properties.get("minimumTlsVersion") in ("TLS1_2", "TLS1_3"),
            "Storage must disable anonymous/shared-key access and require HTTPS with TLS 1.2 or higher")
    require((storage_properties.get("networkAcls") or {}).get("defaultAction", "Allow") == "Allow"
            and (model_properties.get("networkAcls") or {}).get("defaultAction", "Allow") == "Allow",
            "this public-endpoint demo requires already-compatible Storage and model network rules")
    require(model.get("kind") in ("AIServices", "OpenAI"), "a compatible embedding account is required")
    deployment = quote(context.values["AZURE_OPENAI_EMBEDDING_DEPLOYMENT"], safe="")
    embedding = read(f"{model_id}/deployments/{deployment}", "2025-06-01")
    deployed_model = (embedding.get("properties") or {}).get("model") or {}
    require(deployed_model.get("format") == "OpenAI"
            and deployed_model.get("name") == "text-embedding-3-small",
            "the configured deployment must use text-embedding-3-small (1536 dimensions)")
    for container in ("archive-originals", "archive-index-ready"):
        resource = read(f"{storage_id}/blobServices/default/containers/{container}", "2023-05-01")
        require((resource.get("properties") or {}).get("publicAccess") == "None",
                f"the existing {container} container must be private")


def run_indexer(search_url: str, token: str):
    """Request a post-upload run, allowing a bounded wait for the creation run."""
    for attempt in range(13):
        response = send("POST", f"{search_url}/indexers/{INDEXER}/run?api-version={SEARCH_API_VERSION}",
                        token=token, expected=(202, 409))
        if response.status_code == 202:
            return
        if attempt == 12:
            raise RuntimeError(
                "Upload completed but the indexer is still busy. Inspect indexer status, "
                "then request a manual run after it finishes; do not assume all records are indexed."
            )
        time.sleep(5)


def update_search_settings(context: AzureContext):
    """Update semantic ranking and the daily schedule without uploading data.

    Input: the Azure connection for the demo.
    Output: updated Search settings and verification messages; returns None.
    Fetch and preserve existing settings, use their ETags to prevent overwriting
    concurrent changes, and read the results back to verify the update.
    """
    search_url, _, _, _ = context.endpoints()
    token = context.token("https://search.azure.com/")

    def update(kind, name, change):
        """Apply a change to a named Search definition and return its read-back."""
        url = f"{search_url}/{kind}/{name}?api-version={SEARCH_API_VERSION}"
        current = send("GET", url, token=token, expected=(200,)).json()
        etag = current.get("@odata.etag")
        if not etag:
            raise RuntimeError(f"Cannot safely update {name}: missing ETag")
        body = copy.deepcopy(current)
        body.pop("@odata.etag", None)
        body.pop("@odata.context", None)
        change(body)
        before = {key: value for key, value in current.items() if not key.startswith("@odata.")}
        if body != before:
            send("PUT", url, token=token, expected=(200, 201, 204), json=body,
                 headers={"If-Match": etag, "Prefer": "return=representation"})
        return send("GET", url, token=token, expected=(200,)).json()

    desired = semantic_settings()

    def configure_semantic(body):
        """Update the input index definition in place; return None."""
        semantic = body.setdefault("semantic", {}) or {}
        configurations = [item for item in semantic.get("configurations", [])
                          if item["name"] != SEMANTIC_CONFIGURATION]
        configurations.append(desired["configurations"][0])
        body["semantic"] = {**semantic, **desired, "configurations": configurations}

    index = update("indexes", INDEX, configure_semantic)
    semantic = index.get("semantic") or {}
    configured = next((item for item in semantic.get("configurations", [])
                       if item["name"] == SEMANTIC_CONFIGURATION), {})
    if (semantic.get("defaultConfiguration") != SEMANTIC_CONFIGURATION
            or configured.get("prioritizedFields") != desired["configurations"][0]["prioritizedFields"]):
        raise RuntimeError("Semantic configuration read-back did not match the requested fields")
    print(f"Verified semantic configuration {SEMANTIC_CONFIGURATION}; no billing-plan change.")

    def configure_schedule(body):
        """Update the input indexer schedule in place; return None."""
        # Keep an existing schedule anchor so reapplying settings doesn't
        # unexpectedly move the daily run.
        schedule = body.get("schedule") or {}
        start = schedule.get("startTime") or (
            datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=2)
        ).isoformat(timespec="seconds").replace("+00:00", "Z")
        body["schedule"] = {"interval": "P1D", "startTime": start}

    indexer = update("indexers", INDEXER, configure_schedule)
    schedule = indexer.get("schedule") or {}
    if schedule.get("interval") not in ("P1D", "PT24H") or not schedule.get("startTime"):
        raise RuntimeError("Daily indexer schedule read-back failed")
    print(f"Verified daily indexer schedule: {json.dumps(schedule)}. Manual Run remains available.")
    print("Only prepared JSON already in Blob is polled; local XML still needs normalization/upload.")


def setup(context: AzureContext, data_only: bool = False, *, replace_existing: bool = False):
    """Prepare and upload the sample; optionally configure Search objects.

    Input: the Azure connection, upload-only mode and explicit replacement consent.
    Output: uploaded sample files and, optionally, Search settings; returns None.
    Dedicated demo resources only. Fixed demo blobs may be overwritten; deletion
    reconciliation is not implemented. Data-only mode leaves Search definitions
    alone and does not run the indexer. Definition changes are conditional, not a
    transaction: a later failure can leave earlier definitions configured.
    """
    if data_only and replace_existing:
        raise ValueError("--replace-existing is only valid when configuring Search definitions")
    records = normalize_archive(ROOT / "data" / "synthetic-archive.xml")
    search_url, blob_url, model_url, storage_id = context.endpoints()
    validate_resources(context, (search_url, blob_url, model_url, storage_id))
    search_objects = None if data_only else definitions(
        storage_id, model_url, context.values["AZURE_OPENAI_EMBEDDING_DEPLOYMENT"]
    )
    if search_objects is not None:
        search_token = context.token("https://search.azure.com/")
        observed = {}
        for kind, body in search_objects.items():
            url = f"{search_url}/{kind}/{body['name']}?api-version={SEARCH_API_VERSION}"
            response = send("GET", url, token=search_token, expected=(200, 404))
            observed[kind] = (url, response)
        collisions = [kind for kind, (_, response) in observed.items() if response.status_code == 200]
        if collisions and not replace_existing:
            raise RuntimeError(
                "Existing demo Search definitions found; no writes performed. "
                "Use --replace-existing only for dedicated demo resources: " + ", ".join(collisions)
            )
        conditions = {}
        for kind, (_, response) in observed.items():
            if response.status_code == 404:
                conditions[kind] = {"If-None-Match": "*"}
            else:
                etag = response.headers.get("ETag") or response.json().get("@odata.etag")
                if not isinstance(etag, str) or not etag.strip() or etag.strip() == "*":
                    raise RuntimeError(f"Cannot safely replace {kind}: missing or invalid ETag")
                conditions[kind] = {"If-Match": etag}
        # Fail conditional definition writes before touching any existing blobs.
        for kind, body in search_objects.items():
            send("PUT", observed[kind][0], token=search_token, expected=(200, 201, 204),
                 json=body, headers=conditions[kind])
    blob_token = context.token("https://storage.azure.com/")
    for document, original, attachment in records:
        # Keep files to retrieve separate from JSON for the indexer, so the
        # indexer doesn't mistake linked originals or attachments for records.
        objects = [
            ("archive-originals", document["sourceReference"], original, "application/xml"),
            ("archive-originals", document["attachmentReference"], attachment,
             "application/pdf" if document["attachmentReference"].endswith(".pdf") else "text/plain; charset=utf-8"),
            ("archive-index-ready", f"{document['recordId']}.json",
             json.dumps(document, ensure_ascii=False).encode("utf-8"), "application/json"),
        ]
        for container, path, body, content_type in objects:
            url = f"{blob_url}/{container}/{quote(path, safe='/')}"
            send("PUT", url, token=blob_token, expected=(201,), data=body,
                 headers={"x-ms-version": "2023-11-03", "x-ms-blob-type": "BlockBlob",
                          "Content-Type": content_type})
    if search_objects is not None:
        run_indexer(search_url, search_token)
        print(f"Uploaded {len(records)} synthetic records and configured indexer {search_objects['indexers']['name']}.")
    else:
        print(f"Uploaded {len(records)} synthetic records without changing Search definitions.")
        print("Run the indexer manually for immediate refresh, or wait for its daily schedule.")
    print("Inspect indexer status and errors before relying on search results.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--data-only", action="store_true",
                        help="Upload the synthetic data without changing Search definitions")
    action.add_argument("--settings-only", action="store_true",
                        help="Update semantic reranking and daily scheduling without uploading data")
    parser.add_argument("--replace-existing", action="store_true",
                        help="Replace fixed demo Search definitions using observed ETags; dedicated resources only")
    args = parser.parse_args()
    if args.replace_existing and (args.data_only or args.settings_only):
        parser.error("--replace-existing requires the configure action")
    try:
        context = AzureContext()
        if args.settings_only:
            update_search_settings(context)
        else:
            setup(context, data_only=args.data_only, replace_existing=args.replace_existing)
    except (AzureContextError, ValueError, RuntimeError, requests.RequestException) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        sys.exit(1)
