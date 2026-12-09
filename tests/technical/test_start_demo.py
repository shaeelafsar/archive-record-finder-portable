import subprocess
import sys
from types import SimpleNamespace

import pytest

from support.start_demo import main


@pytest.mark.parametrize("action", ["serve", "configure", "upload-only", "search-settings", "evaluate"])
def test_launcher_requires_explicit_config(action):
    completed = subprocess.run(
        [sys.executable, "-m", "support.start_demo", action],
        capture_output=True, text=True,
    )
    assert completed.returncode != 0
    assert "--config" in completed.stderr


@pytest.mark.parametrize("arguments,module_name,options", [
    (["serve"], "app.main", []),
    (["configure"], "demo.configure_search", []),
    (["configure", "--replace-existing"], "demo.configure_search", ["--replace-existing"]),
    (["upload-only"], "demo.configure_search", ["--data-only"]),
    (["search-settings"], "demo.configure_search", ["--settings-only"]),
    (["evaluate", "--baseline", "--suite", "validation"], "demo.evaluate_search",
     ["--suite", "validation", "--baseline"]),
    (["evaluate"], "demo.evaluate_search", ["--suite", "all"]),
    (["evaluate", "--output", "evaluation.json"], "demo.evaluate_search",
     ["--suite", "all", "--output", "evaluation.json"]),
])
def test_actions_use_explicit_configuration(monkeypatch, configuration_file, configuration_values,
                                            arguments, module_name, options):
    calls = []
    monkeypatch.setenv("AZURE_TENANT_ID", "untrusted-cached-value")
    monkeypatch.setattr(sys, "argv", ["start_demo.py", *arguments, "--config", str(configuration_file)])

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=7)

    monkeypatch.setattr("support.start_demo.subprocess.run", run)
    assert main() == 7
    assert len(calls) == 1
    assert calls[0][0] == [sys.executable, "-u", "-m", module_name, *options]
    assert all(calls[0][1]["env"][key] == value for key, value in configuration_values.items())
    assert calls[0][1]["check"] is False


@pytest.mark.parametrize("arguments", [
    ["serve", "--baseline"], ["configure", "--suite", "all"],
    ["upload-only", "--suite", "development"], ["search-settings", "--baseline"],
    ["serve", "--replace-existing"], ["upload-only", "--replace-existing"],
    ["search-settings", "--replace-existing"], ["evaluate", "--replace-existing"],
    ["serve", "--output", "evaluation.json"], ["configure", "--output", "evaluation.json"],
    ["upload-only", "--output", "evaluation.json"], ["search-settings", "--output", "evaluation.json"],
])
def test_incompatible_flags_fail_before_dispatch(monkeypatch, configuration_file, arguments):
    monkeypatch.setattr(sys, "argv", ["start_demo.py", *arguments, "--config", str(configuration_file)])
    monkeypatch.setattr("support.start_demo.subprocess.run", lambda *a, **k: pytest.fail("Dispatched"))
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
