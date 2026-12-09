"""Verify the explicit Azure target before issuing demo data-plane requests."""

# Runtime safeguard shared by the app and demo scripts, not a business scenario.

import json
import os
import re
import shutil
import subprocess
import uuid
from urllib.parse import urlsplit

import requests


class AzureContextError(RuntimeError):
    pass


REQUIRED_VALUES = (
    "AZURE_ENV_NAME", "AZURE_SUBSCRIPTION_ID", "AZURE_TENANT_ID",
    "AZURE_EXPECTED_ACCOUNT", "AZURE_RESOURCE_GROUP",
    "AZURE_SEARCH_SERVICE_NAME", "AZURE_STORAGE_ACCOUNT_NAME",
    "AZURE_FOUNDRY_NAME", "AZURE_OPENAI_EMBEDDING_DEPLOYMENT",
)


def validate_values(values: dict) -> dict[str, str]:
    """Validate explicit public-cloud configuration without contacting Azure."""
    missing = [name for name in REQUIRED_VALUES if name not in values]
    if missing:
        raise ValueError(f"Missing configuration settings: {', '.join(missing)}")
    unknown = set(values) - set(REQUIRED_VALUES)
    if unknown:
        raise ValueError(f"Unknown configuration settings: {', '.join(sorted(unknown))}")
    for name, value in values.items():
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"Configuration setting must be a nonempty string without surrounding whitespace: {name}")
    for name in ("AZURE_SUBSCRIPTION_ID", "AZURE_TENANT_ID"):
        try:
            if str(uuid.UUID(values[name])) != values[name].lower():
                raise ValueError()
        except ValueError as exc:
            raise ValueError(f"Invalid GUID: {name}") from exc
    patterns = {
        "AZURE_RESOURCE_GROUP": r"[A-Za-z0-9_().-]{1,90}",
        "AZURE_SEARCH_SERVICE_NAME": r"[a-z0-9][a-z0-9-]{0,58}[a-z0-9]",
        "AZURE_STORAGE_ACCOUNT_NAME": r"[a-z0-9]{3,24}",
        "AZURE_FOUNDRY_NAME": r"[A-Za-z0-9][A-Za-z0-9-]{0,62}[A-Za-z0-9]",
    }
    for name, pattern in patterns.items():
        if not re.fullmatch(pattern, values[name]) or values[name].endswith("."):
            raise ValueError(f"Invalid Azure resource name: {name}")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", values["AZURE_OPENAI_EMBEDDING_DEPLOYMENT"]):
        raise ValueError("Invalid embedding deployment name")
    return dict(values)


def trusted_endpoint(url: str, suffix: str | tuple[str, ...]) -> str:
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or not parts.hostname.endswith(suffix)
                or parts.username or parts.password or parts.port is not None or parts.netloc.endswith(":")
                or parts.path not in ("", "/") or parts.query or parts.fragment):
            raise ValueError()
    except (TypeError, ValueError) as exc:
        raise AzureContextError(f"Unexpected Azure endpoint for {suffix}") from exc
    return url.rstrip("/")


def configured_endpoint(url: str, name: str, suffixes: tuple[str, ...]) -> str:
    """Accept only the configured resource's exact public-cloud hostname."""
    normalized = trusted_endpoint(url, suffixes)
    if urlsplit(normalized).hostname not in {name.lower() + suffix for suffix in suffixes}:
        raise AzureContextError("Azure endpoint does not match the configured resource name")
    return normalized


class AzureContext:
    def __init__(self):
        try:
            self.values = validate_values({name: os.environ[name] for name in REQUIRED_VALUES if name in os.environ})
        except ValueError as exc:
            raise AzureContextError(str(exc)) from exc
        self.az = shutil.which("az")
        if not self.az:
            raise AzureContextError("Azure CLI is not installed")
        self.verify_identity()

    def _az(self, *args):
        try:
            completed = subprocess.run(
                [self.az, *args], capture_output=True, text=True, check=True, timeout=60
            )
            return json.loads(completed.stdout)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            raise AzureContextError(f"Azure CLI operation failed: {args[0]} {args[1]}") from exc

    def verify_identity(self):
        account = self._az("account", "show", "--subscription", self.values["AZURE_SUBSCRIPTION_ID"], "-o", "json")
        user = account.get("user") or {}
        if (account.get("id", "").lower() != self.values["AZURE_SUBSCRIPTION_ID"].lower()
                or account.get("tenantId", "").lower() != self.values["AZURE_TENANT_ID"].lower()
                or account.get("state") != "Enabled"
                or account.get("environmentName") != "AzureCloud"
                or user.get("type") != "user"
                or user.get("name", "").lower() != self.values["AZURE_EXPECTED_ACCOUNT"].lower()):
            raise AzureContextError("Azure CLI public cloud, subscription, tenant or user does not match the approved target")

    def token(self, resource: str) -> str:
        if resource not in {
            "https://management.azure.com/", "https://search.azure.com/",
            "https://storage.azure.com/", "https://cognitiveservices.azure.com/",
        }:
            raise AzureContextError("Unexpected Azure token resource")
        self.verify_identity()
        token = self._az("account", "get-access-token", "--subscription", self.values["AZURE_SUBSCRIPTION_ID"],
                         "--resource", resource, "-o", "json")
        if token.get("tenant", "").lower() != self.values["AZURE_TENANT_ID"].lower():
            raise AzureContextError("Azure CLI token was issued by an unexpected tenant")
        if not token.get("accessToken"):
            raise AzureContextError("Azure CLI returned no access token")
        return token["accessToken"]

    def resource_id(self, provider: str, kind: str, name: str) -> str:
        return (f"/subscriptions/{self.values['AZURE_SUBSCRIPTION_ID']}"
                f"/resourceGroups/{self.values['AZURE_RESOURCE_GROUP']}"
                f"/providers/{provider}/{kind}/{name}")

    def arm_resource(self, resource_id: str, version: str) -> dict:
        response = requests.get(
            f"https://management.azure.com{resource_id}",
            params={"api-version": version},
            headers={"Authorization": f"Bearer {self.token('https://management.azure.com/')}"},
            timeout=30, allow_redirects=False,
        )
        if response.status_code != 200:
            raise AzureContextError(f"Azure resource read failed with HTTP {response.status_code}")
        data = response.json()
        if data.get("id", "").lower() != resource_id.lower():
            raise AzureContextError("Azure returned a resource outside the expected target")
        return data

    def endpoints(self):
        search_id = self.resource_id("Microsoft.Search", "searchServices", self.values["AZURE_SEARCH_SERVICE_NAME"])
        storage_id = self.resource_id("Microsoft.Storage", "storageAccounts", self.values["AZURE_STORAGE_ACCOUNT_NAME"])
        foundry_id = self.resource_id("Microsoft.CognitiveServices", "accounts", self.values["AZURE_FOUNDRY_NAME"])
        search = self.arm_resource(search_id, "2025-05-01")
        storage = self.arm_resource(storage_id, "2023-05-01")
        foundry = self.arm_resource(foundry_id, "2025-06-01")
        for resource, setting in (
            (search, "AZURE_SEARCH_SERVICE_NAME"), (storage, "AZURE_STORAGE_ACCOUNT_NAME"),
            (foundry, "AZURE_FOUNDRY_NAME"),
        ):
            if resource.get("name", "").lower() != self.values[setting].lower():
                raise AzureContextError("Azure resource name does not match the configured target")
        search_url = configured_endpoint(
            f"https://{search['name']}.search.windows.net",
            self.values["AZURE_SEARCH_SERVICE_NAME"], (".search.windows.net",),
        )
        blob_url = configured_endpoint(
            storage["properties"]["primaryEndpoints"]["blob"],
            self.values["AZURE_STORAGE_ACCOUNT_NAME"], (".blob.core.windows.net",),
        )
        model_url = configured_endpoint(
            foundry["properties"]["endpoint"], self.values["AZURE_FOUNDRY_NAME"],
            (".cognitiveservices.azure.com", ".openai.azure.com", ".services.ai.azure.com"),
        )
        return search_url, blob_url, model_url, storage_id
