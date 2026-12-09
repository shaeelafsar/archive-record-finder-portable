import json
import re
from pathlib import Path

from demo import evaluate_search


ROOT = Path(__file__).resolve().parents[2]


def test_public_endpoint_baseline_preserves_entra_and_private_blob_controls():
    source = (ROOT / "infra" / "modules" / "resources.bicep").read_text(encoding="utf-8")
    assert source.count("publicNetworkAccess: 'Enabled'") == 3
    assert "allowBlobPublicAccess: false" in source
    assert "allowSharedKeyAccess: false" in source
    assert "defaultToOAuthAuthentication: true" in source
    assert "supportsHttpsTrafficOnly: true" in source
    assert "minimumTlsVersion: 'TLS1_2'" in source
    assert source.count("publicAccess: 'None'") == 2
    assert source.count("disableLocalAuth: true") == 2
    assert "semanticSearch: 'free'" in source
    assert "name: 'basic'" in source
    assert "type: 'SystemAssigned'" in source
    assert "networkSecurityPerimeters" not in source
    assert "OperationalInsights" not in source
    assert "br/public:" not in source
    assert "listKeys" not in source
    assert "principalId: search.identity.principalId" in source
    # Reader for the Search indexer, OpenAI inference for index/query vectorization.
    assert "2a2b9908-6ea1-4ae2-8e65-a410df84e7d1" in source
    assert "5e0bd9bd-7b93-4f28-af87-19fc36ad61bd" in source


def test_azd_parameter_contract_matches_subscription_template():
    source = (ROOT / "infra" / "main.bicep").read_text(encoding="utf-8")
    parameters = json.loads((ROOT / "infra" / "main.parameters.json").read_text(encoding="utf-8"))["parameters"]
    declarations = dict(re.findall(r"^param (\w+) (.+)$", source, re.MULTILINE))
    assert "targetScope = 'subscription'" in source
    assert set(parameters) <= declarations.keys()
    required = {name for name, declaration in declarations.items() if "=" not in declaration}
    assert required <= parameters.keys()
    assert parameters["presenterPrincipalId"]["value"] == "${AZURE_PRINCIPAL_ID}"
    assert "embeddingSku" in declarations and "embeddingCapacity" in declarations
    assert "AZURE_SUBSCRIPTION_ID" in source and "AZURE_TENANT_ID" in source


def test_evaluation_defaults_to_json_stdout_without_creating_files(monkeypatch, capsys):
    report = {"summary": {}, "results": []}
    monkeypatch.setattr(evaluate_search, "AzureContext", lambda: object())
    monkeypatch.setattr(evaluate_search, "evaluate", lambda *args, **kwargs: report)
    monkeypatch.setattr(Path, "write_text", lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("Default evaluation must not write files")))
    assert evaluate_search.main([]) == 0
    assert json.loads(capsys.readouterr().out) == report


def test_evaluation_writes_only_explicit_output(monkeypatch, capsys):
    report = {"summary": {}, "results": []}
    writes = []
    monkeypatch.setattr(evaluate_search, "AzureContext", lambda: object())
    monkeypatch.setattr(evaluate_search, "evaluate", lambda *args, **kwargs: report)
    monkeypatch.setattr(Path, "write_text", lambda path, text, **kwargs: writes.append((path, text)))
    assert evaluate_search.main(["--output", "evaluation.json"]) == 0
    assert writes == [(Path("evaluation.json"), json.dumps(report, indent=2) + "\n")]
    assert capsys.readouterr().out == ""


def test_invalid_evaluation_output_fails_without_fallback_file(monkeypatch, capsys):
    writes = []
    monkeypatch.setattr(evaluate_search, "AzureContext", lambda: object())
    monkeypatch.setattr(evaluate_search, "evaluate", lambda *args, **kwargs: {"summary": {}, "results": []})

    def fail(path, *args, **kwargs):
        writes.append(path)
        raise OSError("Output directory does not exist")

    monkeypatch.setattr(Path, "write_text", fail)
    assert evaluate_search.main(["--output", "missing.json"]) == 1
    assert writes == [Path("missing.json")]
    assert "Evaluation failed" in capsys.readouterr().err
