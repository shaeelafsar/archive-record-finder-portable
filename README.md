# Archive Record Finder

A local Azure AI Search demo with 100 fictional XML records and one linked text PDF. Try keyword search, hybrid keyword/vector search with semantic reranking, and exact filters for vendor, document type, invoice/order number, and date. Eight editable presets let you compare results and download the original XML and PDF.

**Status:** Azure resource provisioning was tested, but the full live demo is not verified. A Storage network policy blocked setup before indexing in the test environments. Local tests mock Azure; they do not establish that your subscription can run the demo.

## Safety and support boundary

**Synthetic demo only. Never upload real records, credentials, or secrets.**

**The local application and setup commands use the signed-in operator identity. Search uses its managed identity for service-to-service indexing and vectorization requests to Blob Storage and the embedding model. There is no per-user or document-level authorization. Keep the application on `http://127.0.0.1:8765`. Do not expose it through a proxy, tunnel, container port publication, or public host. Its request token is not a user-authentication system.**

**The template requests public HTTPS endpoints reachable from the internet, without IP allowlists. Requests still require Microsoft Entra authentication and the right permissions. Blob containers are private, and shared keys and anonymous Blob access are disabled. This is not Private Link. Deploy only where your organization permits this setup; do not bypass network or security controls.**

**Setup writes fixed demo blob names. Search definitions use fixed names and refuse existing objects unless `--replace-existing` is explicit. That option can overwrite dedicated demo definitions and data. Use dedicated resources, never a shared production index/container. Upload/setup do not reconcile deletions: removed XML records or blobs can leave stale indexed records.**

**Azure resources, embedding calls, semantic ranking, logging, and scheduled indexer runs can incur charges. Availability, quotas, model deployments, semantic plan limits, policy, and RBAC propagation can prevent operation. The demo relevance floor is not a confidence score and may hide relevant results.**

Default support is **Azure public cloud**: Search `search.windows.net`, Blob `blob.core.windows.net`, and supported Foundry/OpenAI public-cloud endpoints. Sovereign clouds, arbitrary endpoint overrides, private-only networks, production access control, arbitrary XML schemas, scanned-PDF OCR, and deletion reconciliation are not implemented.

## Prerequisites

- Git (or download the repository ZIP), [Python **3.11 or 3.12**](https://www.python.org/downloads/), [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), and a modern browser. The commands below use **PowerShell 7 on Windows**. Other operating systems require equivalent paths and shell syntax and have not been independently tested.
- For a new deployment, [Bicep support for Azure CLI](https://learn.microsoft.com/azure/azure-resource-manager/bicep/install) and permission to create a resource group, deploy resources, and assign Azure roles in an approved subscription. Azure Developer CLI is not required.
- An approved Azure region with Search Basic, semantic ranking, and [availability and quota for `text-embedding-3-small`](https://learn.microsoft.com/azure/ai-services/openai/concepts/models). The template defaults to the regional `Standard` deployment SKU.
- Approved public HTTPS connectivity from your machine to Azure sign-in, management, Search, Blob, and model endpoints, and from Search to Blob and the model. Network policy can block this even if your Azure roles are correct.

## Quickstart

Run these commands in **PowerShell 7 on Windows**, from the repository folder. Replace each value in `<angle-brackets>` with your own value; keep the surrounding quotes. Use the same subscription, region, demo label, and user object ID in the preview and deployment. **Stop if a command fails** and check [Troubleshooting](#troubleshooting).

If you already have compatible, dedicated resources, complete steps 1–3, then follow [Use existing dedicated resources](#use-existing-dedicated-resources).

### 1. Get the code

```powershell
git clone https://github.com/shaeelafsar/archive-record-finder-portable.git
cd archive-record-finder-portable
```

Alternatively, download and extract the repository ZIP, then open a terminal in the extracted folder.

### 2. Install dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Playwright is optional and not needed to run the app. If PowerShell blocks activation, follow your organization's approved execution policy.

### 3. Sign in to Azure

```powershell
az login --tenant '<tenant-id>'
az account set --subscription '<subscription-id>'
az account show --query '{tenant:tenantId,subscription:id,account:user.name}' -o json
az ad signed-in-user show --query id -o tsv
```

Verify the displayed tenant, subscription, and account match your approved target. Copy the last command's user object ID for the next step. The app uses that same signed-in user.

### 4. Preview the deployment

The template creates a dedicated resource group, Search Basic, Storage, an Azure AI Services account with an embedding model, and scoped role assignments. Pick an approved region, such as `eastus`, and a new, generic demo label of at most 32 characters, such as `demo-1234`. The template generates resource names from the label.

```powershell
az deployment sub what-if --subscription '<subscription-id>' --name 'archive-<demo-label>' --location '<region>' `
  --template-file .\infra\main.bicep `
  --parameters environmentName='<demo-label>' location='<region>' presenterPrincipalId='<user-object-id>'
```

**Review the preview and get any required cost approval.** Confirm the group `rg-archive-<demo-label>` is new, and stop if the preview shows anything other than creates in that group. A preview cannot guarantee the effective settings after policy is applied.

### 5. Deploy the resources

Use the **same values** as in step 4:

```powershell
az deployment sub create --subscription '<subscription-id>' --name 'archive-<demo-label>' --location '<region>' `
  --template-file .\infra\main.bicep `
  --parameters environmentName='<demo-label>' location='<region>' presenterPrincipalId='<user-object-id>' `
  --query properties.outputs -o json
```

Wait for the command to finish successfully. Keep its output: you need the resource names in the next step. If it fails, inspect the Azure deployment before retrying.

### 6. Configure the demo

If `config.local.json` already exists, review it instead of overwriting it. Otherwise, copy the example and open it:

```powershell
Copy-Item .\config.example.json .\config.local.json
notepad .\config.local.json
```

Replace all nine placeholders with values from your sign-in and deployment output:

| Config key | Value |
| --- | --- |
| `AZURE_ENV_NAME` | Your demo label |
| `AZURE_SUBSCRIPTION_ID` | Approved subscription ID |
| `AZURE_TENANT_ID` | Approved tenant ID |
| `AZURE_EXPECTED_ACCOUNT` | Signed-in user's exact account name |
| `AZURE_RESOURCE_GROUP` | `AZURE_RESOURCE_GROUP` deployment output |
| `AZURE_SEARCH_SERVICE_NAME` | `AZURE_SEARCH_SERVICE_NAME` output, not a URL |
| `AZURE_STORAGE_ACCOUNT_NAME` | `AZURE_STORAGE_ACCOUNT_NAME` output, not a URL |
| `AZURE_FOUNDRY_NAME` | `AZURE_FOUNDRY_NAME` output, not a URL |
| `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` | `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` output |

Save the file as UTF-8 without a byte-order mark. It is gitignored; keep it private and don't put tokens, passwords, keys, or endpoint overrides in it. The launcher verifies the tenant, subscription, and user before requesting tokens.

### 7. Load the sample data

```powershell
python -m support.start_demo configure --config .\config.local.json
```

This extracts text from the sample XML and PDF, uploads the files, and starts the Search indexer, which generates embeddings. **A successful setup does not mean indexing has finished.** In your Search service's **Indexers** page, wait for `archive-records-indexer` to finish successfully with zero failed items. If it fails, inspect its errors before retrying.

### 8. Run the app

```powershell
python -m support.start_demo serve --config .\config.local.json
```

Open **http://127.0.0.1:8765**. Select **Known invoice: INV-1001**, then click **Search records**. You should see `INV-1001` with **Download original** and **Download attachment** buttons. Try **Describe the repair (Hybrid)** too. Stop the app with Ctrl+C.

If your region doesn't offer the default embedding SKU or quota, review `embeddingSku` and `embeddingCapacity` in [`infra/main.bicep`](infra/main.bicep). Use the same overrides for preview and deployment. The demo requires `text-embedding-3-small` at 1536 dimensions.

## Use existing dedicated resources

Have the resource owner verify these prerequisites; setup does not change Azure networking, authentication, billing plans, or role assignments:

- Search, Storage, and the model account must all be in the **one resource group, subscription, and tenant specified in the configuration**; splitting them across resource groups, subscriptions, or tenants is not supported.
- Dedicated Search **Basic or higher**, compatible public endpoint, Entra data-plane authentication, system-assigned managed identity, and semantic ranker enabled (the template uses the free semantic plan, with its limits).
- Dedicated HTTPS-only Storage with shared-key access and anonymous Blob access disabled; private containers `archive-originals` and `archive-index-ready`.
- Compatible Foundry/Azure AI Services account and a deployed `text-embedding-3-small` model. Both indexing skill and query vectorizer must use that deployment and **1536** dimensions.
- Operator: Reader on the resource group, Search Service Contributor and Search Index Data Contributor on Search, and Storage Blob Data Contributor scoped to the two demo containers (or another approved containing scope). The app does not directly call the model as the operator.
- Search system identity: Storage Blob Data Reader on `archive-index-ready` and Cognitive Services OpenAI User on the model account.
- Approved public HTTPS access, including Search-to-Blob/model access. RBAC alone does not override network policy.

The fixed Search objects are `archive-records`, `archive-records-source`, `archive-records-skillset`, and `archive-records-indexer`. Confirm no unrelated objects/data use those names or either container.

Skip steps 4–5. Follow [step 6](#6-configure-the-demo) using your existing resource names, then continue with steps 7–8. The demo label is a generic configuration value; existing resources do not require a matching tag.

## Refresh or change an existing demo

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

## Live acceptance checklist

Use these checks after setup to verify the demo against your real Azure resources. Verify your Azure target first, and never save access tokens in reports.

### Check the indexer and record count

```powershell
az account show --query '{tenant:tenantId,subscription:id,account:user.name}' -o json
```

Compare the displayed identity and target with `config.local.json`. Replace the placeholders below, then check the run triggered by setup:

```powershell
az rest --subscription '<subscription-id>' --method get --resource https://search.azure.com/ `
  --url 'https://<search-service-name>.search.windows.net/indexers/archive-records-indexer/status?api-version=2025-09-01' `
  --query 'lastResult.{status:status,processed:itemsProcessed,failed:itemsFailed,errors:errors,warnings:warnings}'
```

If the run is in progress, wait and check again. Look for `success`, zero failed items, and no unexpected errors or warnings. To start a new run after a data refresh, use the indexer's **Run** button in the Azure portal. An HTTP 409 can mean a run is already active; don't retry in a loop.

```powershell
az rest --subscription '<subscription-id>' --method get --resource https://search.azure.com/ `
  --url 'https://<search-service-name>.search.windows.net/indexes/archive-records/docs/$count?api-version=2025-09-01'
```

Expect **100 records**. The count alone doesn't verify embeddings or relevance; use the hybrid preset and relevance evaluation below to test search behavior. Inspect the skillset and vectorizer deployment names and schema dimensions if model/vectorizer errors occur.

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
python .\tools\build_distribution.py --output ..\archive-record-finder-source.zip
```

Review the exact extracted file list, source text, and synthetic PDF metadata before sharing. The allowlist is a boundary, not a secret scanner: it cannot recognize secrets inserted into approved source files. ZIP timestamps/order/permissions are normalized for repeatable builds with the same Python/zlib implementation.

## Troubleshooting

- **Config/identity failure:** check strict JSON, all required values, explicit tenant login, selected subscription and exact operator account. Do not edit the validator or rely on cached defaults.
- **Public network access preflight failure:** check **Networking** on Search, Storage, and the model account. A deployment can succeed while an Azure Policy changes the requested `publicNetworkAccess` setting. If policy disables public access, this unchanged demo cannot run there; use an approved compatible environment rather than relaxing the policy.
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
az resource list --subscription '<subscription-id>' --resource-group '<demo-resource-group>' -o table
```

Only after confirming every contained resource is disposable and deletion is approved:

```powershell
az group delete --subscription '<subscription-id>' --name '<demo-resource-group>'
```

Never delete an existing/shared resource group through this procedure. For the existing-resource path, have the owner remove only the four named Search objects and demo-owned blobs/containers after reviewing dependencies and retention requirements; do not delete accounts, unrelated data, shared model deployments, or shared role assignments. Remove local config and evaluation artifacts separately when no longer needed.
