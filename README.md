# Archive Record Finder

A local Azure AI Search demo with 100 fictional XML records, one linked PDF, keyword and hybrid search, filters, and XML/PDF downloads.

**Status:** Resource deployment was tested; live search and downloads are not yet verified. Network policy blocked setup in the test environments.

[UI examples](#ui-examples) | [First-time setup](#setup-installation-and-usage) | [Optional runbook](#runbook-optional) | [Security](#security-considerations)

## UI examples

Recorded screenshots using the fictional sample data, not proof of live acceptance for this portable package. Click an image to enlarge it.

| Hybrid search | Search inside a PDF |
| --- | --- |
| Describe a repair in plain language and see the matching invoice. | Find an invoice using text extracted from its linked PDF. |
| [![Hybrid search for a worn pump seal repair, showing INV-1001 and XML/PDF download buttons.](https://raw.githubusercontent.com/shaeelafsar/archive-record-finder-portable/main/docs/images/hybrid-search.png)](https://raw.githubusercontent.com/shaeelafsar/archive-record-finder-portable/main/docs/images/hybrid-search.png) | [![Keyword search for fifteen-minute pressure hold, showing the phrase in the PDF attachment text for INV-1001.](https://raw.githubusercontent.com/shaeelafsar/archive-record-finder-portable/main/docs/images/pdf-text-search.png)](https://raw.githubusercontent.com/shaeelafsar/archive-record-finder-portable/main/docs/images/pdf-text-search.png) |

## Prerequisites

- **Tools:** Git, [Python 3.11 or 3.12](https://www.python.org/downloads/), [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) with [Bicep](https://learn.microsoft.com/azure/azure-resource-manager/bicep/install), and a browser.
- **Terminal:** PowerShell 7 on Windows. Other operating systems need equivalent commands and have not been independently tested.
- **Azure permissions:** Create a resource group, deploy resources, and assign roles in an approved subscription.
- **Azure availability:** Search Basic, semantic ranking, and [quota for `text-embedding-3-small`](https://learn.microsoft.com/azure/ai-services/openai/concepts/models) with regional `Standard` deployment.
- **Network:** Approved public HTTPS access from your machine to Azure, and from Search to Blob Storage and the model. No VPN is assumed.

## Security considerations

- **Synthetic data only.** Never upload real records, credentials, or secrets.
- **Local use only.** Keep the app on `http://127.0.0.1:8765`; do not publish or tunnel it. There is no user login or document-level authorization; its request token is not a login system.
- **Public Azure endpoints.** No IP allowlists or Private Link. Entra authentication is required; Blob containers are private, with anonymous access and shared keys disabled. Do not bypass your organization's policies.
- **Private local config.** `config.local.json` is gitignored. Never commit it, access tokens, logs, or evaluation reports.
- **Dedicated resources only.** Uploads overwrite matching demo files; replacement can overwrite Search definitions. Removing local records does not remove previously indexed data.
- **Charges continue when the app stops.** Search, model usage, Storage, semantic requests, logging, and scheduled indexing may incur costs. Review pricing and delete the dedicated group when finished.

## Setup, installation, and usage

Follow these steps once. Replace `<placeholders>` with your values, keeping the quotes. **Stop if a command fails.** Already have resources? See the [runbook](#runbook-optional).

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

If PowerShell blocks activation, follow your organization's approved execution policy.

### 3. Sign in to Azure

```powershell
az login --tenant '<tenant-id>'
az account set --subscription '<subscription-id>'
az account show --query '{tenant:tenantId,subscription:id,account:user.name}' -o json
az ad signed-in-user show --query id -o tsv
```

Verify the displayed target and account. Copy the last command's output as `<user-object-id>`.

### 4. Preview the deployment

Choose an approved `<region>` and a new `<demo-label>` of at most 32 characters, such as `demo-1234`. Bicep generates the resource names.

```powershell
az deployment sub what-if --subscription '<subscription-id>' --name 'archive-<demo-label>' --location '<region>' `
  --template-file .\infra\main.bicep `
  --parameters environmentName='<demo-label>' location='<region>' presenterPrincipalId='<user-object-id>'
```

Review the costs and preview. Proceed only if it creates a **new** `rg-archive-<demo-label>` group and its resources, without changing existing resources.

### 5. Deploy the resources

Use the **same values** as in step 4:

```powershell
az deployment sub create --subscription '<subscription-id>' --name 'archive-<demo-label>' --location '<region>' `
  --template-file .\infra\main.bicep `
  --parameters environmentName='<demo-label>' location='<region>' presenterPrincipalId='<user-object-id>' `
  --query properties.outputs -o json
```

Wait for success. Keep the output for the next step.

### 6. Configure the demo

If `config.local.json` already exists, review it instead of overwriting it. Otherwise, copy the example and open it:

```powershell
Copy-Item .\config.example.json .\config.local.json
notepad .\config.local.json
```

Replace all nine placeholders:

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

Save as UTF-8 without a byte-order mark. The launcher checks the configured tenant, subscription, and user before requesting tokens.

### 7. Load the sample data

```powershell
python -m support.start_demo configure --config .\config.local.json
```

In Azure Portal, open your Search service's **Indexers** page. Wait for `archive-records-indexer` to finish successfully with zero failed items.

### 8. Run the app

```powershell
python -m support.start_demo serve --config .\config.local.json
```

Open **http://127.0.0.1:8765**:

1. Select **Known invoice: INV-1001**, then **Search records**.
2. Try **Download original**, **Download attachment**, and **Describe the repair (Hybrid)**.
3. Stop the app with **Ctrl+C**.

---

## Runbook (optional)

First-time setup ends above. Use only the sections you need below, from the repository folder with the virtual environment activated.

### Start the demo again

From the repository folder:

```powershell
.\.venv\Scripts\Activate.ps1
python -m support.start_demo serve --config .\config.local.json
```

### Upload more synthetic records

Edit `data\synthetic-archive.xml`, keeping the existing record format and unique IDs. For text PDF attachments, use `data\attachments\<record-id>.pdf` and the matching XML reference. This is not a general file-upload or OCR tool.

```powershell
python -m support.start_demo upload-only --config .\config.local.json
```

In Azure Portal, select your Search service → **Indexers** → `archive-records-indexer` → **Run**. Otherwise, its daily schedule picks up the prepared blobs. It does not watch local files.

**Removing a local record does not delete its old blobs or search result.**

### Update Search settings

Updates semantic configuration and the daily schedule without uploading data:

```powershell
python -m support.start_demo search-settings --config .\config.local.json
```

### Evaluate sample search results

```powershell
python -m support.start_demo evaluate --config .\config.local.json --suite all
```

This tests expected sample IDs and ranks against live Azure resources and prints a report. It is not a production-quality benchmark. The demo relevance cutoff is not a confidence score and may hide relevant results.

### Troubleshoot a failed step

| Problem | What to check |
| --- | --- |
| Config or sign-in error | All nine config values, exact account name, tenant, and subscription. |
| Public access disabled or HTTP 403 | Resource **Networking**, role assignments, and propagation. Policy can change settings after deployment. Ask the resource owner; do not bypass controls. |
| No results or indexing failed | Indexer's latest errors, Search-to-Storage/model permissions, and model quota. |
| Hybrid search fails | Semantic ranker availability and limits; `text-embedding-3-small` with 1536 dimensions. |
| Existing definitions / HTTP 412 | Check ownership before replacement; do not blindly retry a concurrent-change error. |
| Local app fails | Use exactly `http://127.0.0.1:8765`; check for another app using that port. Do not disable access checks. |

<details>
<summary>Use existing dedicated resources</summary>

Complete setup steps 1-3, skip deployment steps 4-5, then continue at step 6 with existing names. Have the owner verify:

- All three services are in the configured resource group, subscription, and tenant, with approved public HTTPS connectivity.
- Search Basic or higher: Entra-only authentication, system-assigned identity, and semantic ranker enabled.
- Storage: HTTPS-only, shared keys and anonymous access disabled; private containers `archive-originals` and `archive-index-ready`.
- Model account: Entra-only authentication and `text-embedding-3-small`; skill and vectorizer use the same deployment at 1536 dimensions.
- Your roles: group Reader, Search Service Contributor, Search Index Data Contributor, and Storage Blob Data Contributor on both demo containers.
- Search identity roles: Storage Blob Data Reader on `archive-index-ready` and Cognitive Services OpenAI User on the model account.

The four fixed Search names are `archive-records`, `archive-records-source`, `archive-records-skillset`, and `archive-records-indexer`. Only replace definitions known to belong to this demo:

```powershell
python -m support.start_demo configure --config .\config.local.json --replace-existing
```

</details>

<details>
<summary>Run local tests or build a source ZIP</summary>

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest tests\technical tests\business\test_record_search.py -q
python .\tools\build_distribution.py --output ..\archive-record-finder-source.zip
```

Local tests mock Azure and do not deploy resources. The ZIP builder excludes local configuration, Git history, caches, and reports; it is not a secret scanner. Review source and PDF metadata before sharing. Use a new output path outside the source folder.

</details>

### Delete the demo resources

**Destructive: only for the dedicated group created by this demo.** Check the target against `config.local.json` and inspect the contents first:

```powershell
az resource list --subscription '<subscription-id>' --resource-group '<demo-resource-group>' -o table
```

With owner approval, delete only if every resource shown is disposable:

```powershell
az group delete --subscription '<subscription-id>' --name '<demo-resource-group>'
```

Never delete a shared group. For existing resources, ask the owner to remove only demo-owned Search objects and blobs after checking dependencies and retention. Remove private local config and reports separately.

**Limits:** Azure public cloud only; no private-only networks, sovereign clouds, arbitrary endpoint overrides, production authorization, arbitrary XML import, scanned-PDF OCR, or automatic deletion reconciliation.
