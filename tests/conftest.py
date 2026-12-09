"""Test clients and owned-browser lifecycle, kept out of the business scenarios."""

import json
import os
import queue
import socket
import subprocess
import sys
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]


def pytest_configure(config):
    config.addinivalue_line("markers", "browser: requires Playwright and an installed Chromium browser")
    config.addinivalue_line("markers", "live_azure: explicit public-cloud Azure access; skipped by default, not acceptance evidence")


@pytest.fixture(autouse=True)
def forbid_implicit_azure_access(monkeypatch, request):
    if (request.node.get_closest_marker("live_azure")
            and os.environ.get("RUN_LIVE_DEMO_CHECK") == "1" and os.environ.get("DEMO_CONFIG")):
        return

    def blocked(*args, **kwargs):
        pytest.fail("Default tests must mock outbound requests and Azure CLI calls")

    monkeypatch.setattr("requests.sessions.Session.request", blocked)
    monkeypatch.setattr("support.azure_context.AzureContext._az", blocked)


@pytest.fixture
def configuration_values():
    return {
        "AZURE_ENV_NAME": "demo", "AZURE_SUBSCRIPTION_ID": "11111111-1111-1111-1111-111111111111",
        "AZURE_TENANT_ID": "22222222-2222-2222-2222-222222222222",
        "AZURE_EXPECTED_ACCOUNT": "presenter@example.test", "AZURE_RESOURCE_GROUP": "demo-group",
        "AZURE_SEARCH_SERVICE_NAME": "demo-search", "AZURE_STORAGE_ACCOUNT_NAME": "demostorage",
        "AZURE_FOUNDRY_NAME": "demo-foundry", "AZURE_OPENAI_EMBEDDING_DEPLOYMENT": "demo-embedding",
    }


@pytest.fixture
def configuration_file(configuration_values):
    path = ROOT / f".test-config-{uuid.uuid4().hex}.json"
    path.write_text(json.dumps(configuration_values), encoding="utf-8")
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


@pytest.fixture
def presenter_client():
    class Context:
        def token(self, resource):
            return "mock-token"

    with TestClient(create_app(Context(), "https://demo.search.windows.net",
                               "https://demo.blob.core.windows.net", "private-capability"),
                    base_url="http://127.0.0.1:8765") as client:
        yield client


@pytest.fixture
def offline_browser(presenter_client):
    """Route an isolated browser to the test app without a server or Azure."""
    playwright_api = pytest.importorskip("playwright.sync_api")
    with playwright_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            context = browser.new_context(accept_downloads=True)
            errors = []
            context.on("weberror", lambda error: errors.append(str(error.error)))

            def handle(route):
                request = route.request
                target = urlsplit(request.url)
                if target.scheme != "http" or target.netloc != "127.0.0.1:8765":
                    route.abort()
                    pytest.fail("Offline browser attempted an unexpected network request")
                response = presenter_client.request(
                    request.method, request.url, headers=request.headers,
                    content=request.post_data_buffer,
                )
                route.fulfill(status=response.status_code, headers=dict(response.headers),
                              body=response.content)

            context.route("**/*", handle)
            yield context
            assert not errors, errors
        finally:
            browser.close()


@pytest.fixture
def mock_archive(monkeypatch):
    """Supply fictional Search/Blob replies; capture requests without Azure."""
    from demo.normalize_archive import normalize_archive

    documents = {}
    files = {}
    for document, source, attachment in normalize_archive(ROOT / "data" / "synthetic-archive.xml"):
        documents[document["recordId"]] = document
        files[document["sourceReference"]] = source
        files[document["attachmentReference"]] = attachment
    archive = SimpleNamespace(
        documents=documents, results=[documents["INV-1001"]],
        status_code=200, queries=[], downloads=[],
    )

    def search(url, **kwargs):
        assert url == "https://demo.search.windows.net/indexes/archive-records/docs/search"
        archive.queries.append(kwargs["json"])
        return SimpleNamespace(
            status_code=archive.status_code, text="Mock service error",
            json=lambda: {"value": archive.results, "@odata.count": len(archive.results)},
        )

    def download(url, **kwargs):
        prefix = "https://demo.blob.core.windows.net/archive-originals/"
        assert url.startswith(prefix)
        path = url.removeprefix(prefix)
        archive.downloads.append(path)
        return SimpleNamespace(status_code=200, iter_content=lambda size: iter([files[path]]),
                               close=lambda: None)

    monkeypatch.setattr("app.main.requests.post", search)
    monkeypatch.setattr("app.main.requests.get", download)
    return archive


@pytest.fixture
def live_presenter():
    if os.environ.get("RUN_LIVE_DEMO_CHECK") != "1" or not os.environ.get("DEMO_CONFIG"):
        pytest.skip("Live Azure/browser check requires RUN_LIVE_DEMO_CHECK=1 and DEMO_CONFIG; not acceptance evidence")
    return live_presenter_session


@contextmanager
def live_presenter_session():
    """Explicit live Azure check; uses public-cloud configuration and a browser."""
    from playwright.sync_api import expect, sync_playwright

    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 8765)) == 0:
            pytest.fail("Port 8765 is already owned; do not disturb its process")
    from support.start_demo import load_configuration

    if os.environ.get("RUN_LIVE_DEMO_CHECK") != "1" or not os.environ.get("DEMO_CONFIG"):
        pytest.fail("Live Azure/browser checks require both explicit opt-in settings")
    values = load_configuration(os.environ["DEMO_CONFIG"])
    server = subprocess.Popen(
        [sys.executable, "-u", "-m", "app.main"], cwd=ROOT,
        env={**os.environ, **values}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    lines = queue.Queue()

    def read_output():
        for line in server.stdout:
            lines.put(line)

    threading.Thread(target=read_output, daemon=True).start()
    scenarios = []
    errors = []
    try:
        line = lines.get(timeout=90)
        prefix = "Archive Record Finder: "
        assert line.startswith(prefix), "Presenter startup failed; no app address was issued"
        app_url = line.removeprefix(prefix).strip()
        assert app_url == "http://127.0.0.1:8765"
        assert server.poll() is None
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                context = browser.new_context(accept_downloads=True)
                page = context.new_page()
                page.on("pageerror", lambda error: errors.append(str(error)))
                response = page.goto(app_url, wait_until="domcontentloaded")
                assert response.status == 200
                expect(page.get_by_role("heading", name="Archive Record Finder")).to_be_visible()
                assert "#" not in page.url
                yield page, scenarios
                assert page.request.post("http://127.0.0.1:8765/api/search", data={}).status == 403
                scenarios.append("API still rejects requests without the automatic page token")
                assert not errors
            finally:
                browser.close()
    finally:
        if server.poll() is None:
            server.terminate()
        server.wait(timeout=15)
        server.stdout.close()
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", 8765)) != 0, "Owned presenter did not stop"
