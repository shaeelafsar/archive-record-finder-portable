# Archive Record Finder

A local, synthetic Azure AI Search demo with 100 fictional XML records, one linked text PDF, eight editable search presets, and authenticated XML/PDF downloads. Preparation extracts XML and PDF text into JSON blobs; a Search indexer embeds that text. The UI offers keyword search and hybrid keyword/vector search with semantic reranking, plus exact vendor, document type, invoice/order number, and inclusive date filters.

## Safety and support boundary

**Synthetic demo only. Never upload real records, credentials, or secrets.**

**The local application and setup commands use the signed-in operator identity. Search uses its managed identity for service-to-service indexing and vectorization requests to Blob Storage and the embedding model. There is no per-user or document-level authorization. Keep the application on `http://127.0.0.1:8765`. Do not expose it through a proxy, tunnel, container port publication, or public host. Its request token is not a user-authentication system.**

**Azure endpoints are authenticated public HTTPS endpoints; Blob containers are private, not anonymously accessible. This does not mean Private Link. Your administrator must approve connectivity, identity, RBAC, regional/model availability, and recipient security policies. Do not disable or bypass controls to run the demo. There is no universal tenant/security compatibility guarantee.**

**Setup writes fixed demo blob names. Search definitions use fixed names and refuse existing objects unless `--replace-existing` is explicit. That option can overwrite dedicated demo definitions and data. Use dedicated resources, never a shared production index/container. Upload/setup do not reconcile deletions: removed XML records or blobs can leave stale indexed records.**

**Azure resources, embedding calls, semantic ranking, logging, and scheduled indexer runs can incur charges. Availability, quotas, model deployments, semantic plan limits, policy, and RBAC propagation can prevent operation. The demo relevance floor is not a confidence score and may hide relevant results.**

Default support is **Azure public cloud**: Search `search.windows.net`, Blob `blob.core.windows.net`, and supported Foundry/OpenAI public-cloud endpoints. Sovereign clouds, arbitrary endpoint overrides, private-only networks, production access control, arbitrary XML schemas, scanned-PDF OCR, and deletion reconciliation are not implemented.

**Live Azure acceptance has NOT BEEN EXECUTED for this portable package.** The commands below are an operator-run acceptance procedure, not evidence of deployment, policy compliance, or successful cloud operation. Offline tests mock Azure and do not establish live service readiness.

## Prerequisites

- Python **3.11 or 3.12**, a terminal, and a modern local browser. Windows PowerShell examples follow; Python application code is portable, but other operating systems require equivalent activation, paths, and shell syntax and have not been independently certified here.
- Azure CLI (`az`) signed into your explicitly selected tenant/subscription. Fresh deployment also needs the Azure CLI Bicep capability available beforehand. Azure Developer CLI is not required for the commands below.
- An approved Azure subscription, region supporting the selected Search/Foundry features, and available `text-embedding-3-small` quota. Fresh provisioning requires resource deployment and role-assignment authority at the relevant scopes; existing-resource use needs the roles below.
- Ordinary approved HTTPS connectivity from the operator to Azure management/login, Search, Blob, and model endpoints, and service-to-service Search connectivity to Blob and the model. No shared keys or SAS credentials are needed.

Runtime/preparation dependencies are pinned in `requirements.txt`: FastAPI, Uvicorn, Requests, and pypdf. `requirements-dev.txt` adds pytest, bounded httpx, and ReportLab for synthetic PDF test fixtures. Playwright is optional and is not required to run the app.

## Quickstart (operator actions; NOT EXECUTED)

Re-read the bold warnings above before proceeding. Run from the extracted source directory.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

$TenantId = '<tenant-guid>'
$SubscriptionId = '<subscription-guid>'
$ExpectedAccount = '<approved-operator-sign-in-name>'
az login --tenant $TenantId
az account set --subscription $SubscriptionId
az account show --query '{tenant:tenantId,subscription:id,account:user.name}' -o json
```

Verify all three displayed values against your approved target; stop on mismatch. The launcher additionally verifies explicit target identity before obtaining tokens. It does not discover configuration from home directories, `.azure`, CLI defaults, or an environment label.

Choose **one** resource path below, then create configuration and run setup.

### A. Fresh dedicated deployment (NOT EXECUTED)

The subscription-scope template creates a dedicated resource group, Search, Storage, Foundry with a `text-embedding-3-small` deployment, and scoped roles. Review both Bicep files before running. Generated names avoid a machine-specific naming convention.

```powershell
$Location = '<approved-region>'
$EnvironmentName = '<generic-demo-label>'
$PrincipalId = az ad signed-in-user show --query id -o tsv
if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve the approved signed-in operator' }

az deployment sub what-if --subscription $SubscriptionId --name archive-demo-preview --location $Location `
  --template-file .\infra\main.bicep `
  --parameters environmentName=$EnvironmentName location=$Location presenterPrincipalId=$PrincipalId
if ($LASTEXITCODE -ne 0) { throw 'Deployment preview failed' }

# After reviewing the preview and obtaining any required resource/cost approval:
$Deployment = az deployment sub create --subscription $SubscriptionId --name archive-demo --location $Location `
  --template-file .\infra\main.bicep `
  --parameters environmentName=$EnvironmentName location=$Location presenterPrincipalId=$PrincipalId `
  --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Deployment failed; inspect before retrying' }
$Deployment.properties.outputs | ConvertTo-Json -Depth 10
```

Copy the output resource names into the JSON configuration described below. Keep `embeddingDeploymentName` aligned with configuration; its template default is `archive-embeddings`. Optional template overrides include `resourceGroupName`, `searchName`, `storageName`, `foundryName`, `embeddingDeploymentName`, `embeddingSku`, and `embeddingCapacity`. Region/quota may require approved model-capacity adjustments; changing model family or embedding dimensions is not supported.

### B. Existing dedicated resources (NOT EXECUTED)

Have the resource owner verify these prerequisites; configuration does not silently change Azure networking, authentication policy, semantic billing plans, or role assignments:

- Search, Storage, and the model account must all be in the **one resource group, subscription, and tenant specified in the configuration**; splitting them across resource groups, subscriptions, or tenants is not supported.
- Dedicated Search **Basic or higher**, compatible public endpoint, Entra data-plane authentication, system-assigned managed identity, and semantic ranker enabled (the template uses the free semantic plan, with its limits).
- Dedicated HTTPS-only Storage with shared-key access and anonymous Blob access disabled; private containers `archive-originals` and `archive-index-ready`.
- Compatible Foundry/Azure AI Services account and a deployed `text-embedding-3-small` model. Both indexing skill and query vectorizer must use that deployment and **1536** dimensions.
- Operator: Reader on the resource group, Search Service Contributor and Search Index Data Contributor on Search, and Storage Blob Data Contributor scoped to the two demo containers (or another approved containing scope). The app does not directly call the model as the operator.
- Search system identity: Storage Blob Data Reader on `archive-index-ready` and Cognitive Services OpenAI User on the model account.
- Approved public HTTPS access, including Search-to-Blob/model access. RBAC alone does not override network policy.

The fixed Search objects are `archive-records`, `archive-records-source`, `archive-records-skillset`, and `archive-records-indexer`. Confirm no unrelated objects/data use those names or either container.

### Explicit configuration

```powershell
Copy-Item .\config.example.json .\config.local.json
```

Edit `config.local.json` as a JSON object with all nine nonempty string values:

| Key | Operator-supplied value |
| --- | --- |
| `AZURE_ENV_NAME` | Generic deployment label; no existing-resource tag requirement |
| `AZURE_SUBSCRIPTION_ID` | Approved subscription GUID |
| `AZURE_TENANT_ID` | Approved tenant GUID |
| `AZURE_EXPECTED_ACCOUNT` | Exact approved CLI account name |
| `AZURE_RESOURCE_GROUP` | Dedicated resource group name |
| `AZURE_SEARCH_SERVICE_NAME` | Search service name, not a URL |
| `AZURE_STORAGE_ACCOUNT_NAME` | Storage account name, not a URL |
| `AZURE_FOUNDRY_NAME` | Foundry/model account name |
| `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` | Deployment name, not the model family name |

Keep the actual file private and out of packages/version control. Do not add tokens, passwords, keys, or endpoint overrides. The launcher validates this file and passes values only into its child process environment.

### Prepare, index, and start (NOT EXECUTED)

```powershell
python -m support.start_demo configure --config .\config.local.json
```

Setup first performs read-only compatibility checks of the resources, model deployment and private containers, then preflights existing Search definitions. It creates/configures the data source, index, skillset and daily indexer before uploading prepared records plus original XML/PDF, then requests an indexer run. It waits briefly if the newly created indexer is busy; if that wait expires, inspect status and run it manually using the acceptance commands below. These checks do not prove effective inherited/custom RBAC or repair resource settings. **A completed setup command does not mean indexing has finished.** Check status, errors, counts, and vectors below before presenting.

If existing definitions belong exclusively to this demo and replacement is approved:

```powershell
python -m support.start_demo configure --config .\config.local.json --replace-existing
```

To re-upload changed synthetic source data without replacing Search definitions, or to update semantic configuration/daily scheduling:

```powershell
python -m support.start_demo upload-only --config .\config.local.json
python -m support.start_demo search-settings --config .\config.local.json
```

Re-run the indexer after upload-only for immediate refresh. Its daily schedule polls prepared blobs; it does not watch local XML or extract files from the laptop.

```powershell
python -m support.start_demo serve --config .\config.local.json
```

Open **http://127.0.0.1:8765** (not a different host name). Stop with Ctrl+C. Selecting a preset only fills editable criteria; click **Search records** to execute. The XML download preserves the source XML while search content includes extracted PDF text. The sample PDF is text-based; there is no OCR or arbitrary-PDF upload workflow.

## Live acceptance checklist — NOT EXECUTED

Only run after target verification and resource approval. These commands use the same explicit config; check native command exit codes and stop on failures. Never save access tokens in reports.

### Indexer run, status, count, and vector presence

```powershell
$Config = Get-Content .\config.local.json -Raw | ConvertFrom-Json
az account show --query '{tenant:tenantId,subscription:id,account:user.name}' -o json
# Compare the displayed identity/target to $Config again before these direct CLI calls.
$SearchUrl = "https://$($Config.AZURE_SEARCH_SERVICE_NAME).search.windows.net"
$ApiVersion = '2025-09-01'
$IndexerUrl = "$SearchUrl/indexers/archive-records-indexer"

az rest --method post --resource https://search.azure.com/ `
  --url "$IndexerUrl/run?api-version=$ApiVersion"
# HTTP 409 can mean a run is already active: inspect status, do not loop run requests.
az rest --method get --resource https://search.azure.com/ `
  --url "$IndexerUrl/status?api-version=$ApiVersion"
# Wait, then repeat status manually until lastResult.status is success.
# Require zero failed items and review every warning/error in lastResult/executionHistory.

$Count = az rest --method get --resource https://search.azure.com/ `
  --url "$SearchUrl/indexes/archive-records/docs/`$count?api-version=$ApiVersion"
if ($LASTEXITCODE -ne 0 -or [int]$Count -ne 100) { throw 'Expected exactly 100 records' }

$Index = az rest --method get --resource https://search.azure.com/ `
  --url "$SearchUrl/indexes/archive-records?api-version=$ApiVersion" | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Cannot read index schema' }
$Field = $Index.fields | Where-Object name -eq 'contentVector'
if ($Field.dimensions -ne 1536) { throw 'Embedding dimension mismatch' }
# contentVector is intentionally non-retrievable. A pure-vector query checks stored vectors.
$Vector = @(1.0) + @(0.0) * 1535
$Body = @{
  vectorQueries = @(@{kind='vector'; vector=$Vector; fields='contentVector'; k=100; exhaustive=$true})
  select='recordId'; top=100
} | ConvertTo-Json -Depth 8 -Compress
$Body | Set-Content .\vector-check.local.json -Encoding ascii
$Vectors = az rest --method post --resource https://search.azure.com/ `
  --headers 'Content-Type=application/json' `
  --url "$SearchUrl/indexes/archive-records/docs/search?api-version=$ApiVersion" `
  --body '@vector-check.local.json' | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or @($Vectors.value).Count -ne 100) {
  throw 'Expected 100 vector-searchable records; inspect indexer/model errors'
}
Remove-Item .\vector-check.local.json
```

The arbitrary numeric vector checks presence, not relevance. Inspect the skillset and vectorizer deployment names as well as schema dimensions if model/vectorizer errors occur.

### Eight presets and authenticated downloads

With the app running, select and execute each preset. Expected checks, **not observed results**:

| Preset | Expected check |
| --- | --- |
| Known invoice: INV-1001 | Only INV-1001; original XML and PDF download successfully |
| Northstar 2019 invoice | Only INV-1001 under exact vendor/type/date constraints |
| Describe the repair (Keyword) | INV-1001 appears; word-match order need not match hybrid |
| Describe the repair (Hybrid) | INV-1001 first; relevance ranking shown |
| Spare parts, not a repair (Hybrid) | PO-2001 first |
| Casing repair, not a seal (Hybrid) | INV-1005 first |
| PDF pressure hold (Keyword) | Only INV-1001 from the phrase inside the PDF |
| Describe the PDF (Hybrid) | INV-1001 first |

For both PDF presets, download original and attachment. The PDF must contain “fifteen-minute pressure hold” and “Bench gauge verification completed before release.” The original XML must contain the attachment reference, not those PDF-only phrases. Edit vendor to `Harbor Valve Works`; the attachment search should return no results and clear its preset caption. Verify downloads without making containers public.

Optional automated browser checks exercise all eight presets/downloads and additional constraints; the live harness owns and stops its own loopback server, so stop any manually running instance first:

```powershell
python -m pip install -r requirements-dev.txt
python -m pip install "playwright>=1.51,<2"
python -m playwright install chromium
$env:RUN_LIVE_DEMO_CHECK = '1'
$env:DEMO_CONFIG = (Resolve-Path .\config.local.json).Path
python -m pytest tests\business\test_presenter_live.py -q
Remove-Item Env:\RUN_LIVE_DEMO_CHECK
Remove-Item Env:\DEMO_CONFIG
```

### Live relevance evaluation

```powershell
python -m support.start_demo evaluate --config .\config.local.json --suite all
# Optional explicit local report (keep private; not included in the distribution):
python -m support.start_demo evaluate --config .\config.local.json --suite all --output .\evaluation.local.json
```

Require exit code zero; inspect all expected IDs, hybrid ranks, and summary counts. Keyword free-text results are a comparison baseline, not a guarantee of matching semantic expectations. Development and validation suites are small synthetic examples, not evidence of production quality.

The evaluator emits its JSON report on stdout and progress on stderr; persist it only to an explicitly chosen private location if needed. Generated reports are never part of the source distribution.

## Local tests and source packaging

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest tests\technical tests\business\test_record_search.py -q
# Optional, after the Playwright setup above; mocked Azure, no live service validation:
python -m pytest tests\business\test_presenter_offline.py -q
# Packaging-only boundaries, independent of application fixtures:
python -m pytest tests\technical\test_distribution.py --confcutdir=tests\technical -q
```

No Azure provisioning happens during these local tests. Browser tests skip when optional Playwright is absent; the live walkthrough requires both explicit opt-in and explicit config.

The packager uses an exact file allowlist, not root recursion. Local config/state, Git history, caches, virtual environments, logs, plans, presentations, and generated reports are excluded. Only the known synthetic PDF is permitted as binary content. Source/output links and Windows reparse points are rejected; output must be outside the source tree and must not already exist. Missing approved files fail closed.

After all source slices and tests are reviewed, the release operator can run:

```powershell
# NOT EXECUTED as part of the portable implementation acceptance.
python .\tools\build_distribution.py --output ..\archive-record-finder-source.zip
```

Review the exact extracted file list, source text, and synthetic PDF metadata before sharing. The allowlist is a boundary, not a secret scanner: it cannot recognize secrets inserted into approved source files. ZIP timestamps/order/permissions are normalized for repeatable builds with the same Python/zlib implementation.

## Troubleshooting

- **Config/identity failure:** check strict JSON, all required values, explicit tenant login, selected subscription and exact operator account. Do not edit the validator or rely on cached defaults.
- **403:** distinguish wrong identity/role from recipient network restrictions. Verify role scopes and propagation, then involve the resource owner; do not make Blob public, enable keys, or bypass a perimeter.
- **Definition collision / 412:** inspect ownership and concurrent changes. Use replacement only for these dedicated objects; an ETag conflict needs review, not a blind retry.
- **Missing results / count below 100:** inspect indexer last result, per-item errors, source container, Search identity permissions and embedding quota. A successful upload is not a successful indexing run.
- **Vector/model errors:** confirm `text-embedding-3-small`, deployed model availability, identical skill/vectorizer deployment names, 1536 dimensions, and Search-to-model RBAC/connectivity.
- **Hybrid/semantic failure:** check semantic enablement, plan allowance, region and throttling. The app surfaces ranking errors; it does not silently pretend keyword ranking is semantic ranking.
- **Loopback 403 / port occupied:** use the exact URL and UI-generated request token. Stop only your own server; do not disable Host/Origin checks or kill unrelated listeners.
- **PDF extraction fails:** use the unmodified synthetic text PDF. Scanned, encrypted, malformed, oversized, or arbitrary-schema documents are outside this demo.

## Costs and scoped cleanup

Stopping the local app does **not** stop Azure charges. Search capacity, model usage/deployments, Storage, semantic requests, scheduled indexing and any platform logging may continue. Review current regional pricing and budgets before deploying. Remove the daily indexer or dedicated resources when no longer needed, with resource-owner approval.

For a **fresh, dedicated group created solely by this demo**, inspect its full contents before deletion:

```powershell
# DESTRUCTIVE, NOT EXECUTED. Recheck tenant/subscription and the explicit config first.
$Config = Get-Content .\config.local.json -Raw | ConvertFrom-Json
az resource list --subscription $Config.AZURE_SUBSCRIPTION_ID `
  --resource-group $Config.AZURE_RESOURCE_GROUP -o table
# Only after confirming every contained resource is disposable and deletion is approved:
az group delete --subscription $Config.AZURE_SUBSCRIPTION_ID `
  --name $Config.AZURE_RESOURCE_GROUP
```

Never delete an existing/shared resource group through this procedure. For the existing-resource path, have the owner remove only the four named Search objects and demo-owned blobs/containers after reviewing dependencies and retention requirements; do not delete accounts, unrelated data, shared model deployments, or shared role assignments. Remove local config and evaluation artifacts separately when no longer needed.
