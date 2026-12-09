"""Loopback-only presenter application with automatic local request protection."""

# Input: requests from the local demo page.
# Output: the page, search results, or downloaded files.

import secrets
from html import escape
from pathlib import Path
from urllib.parse import quote

import requests
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from app.query import allowed_blob_path, build_query, prepare_results
from support.azure_context import AzureContext, AzureContextError


def create_app(context, search_url, blob_url, capability):
    """Serve the local presenter UI and proxy Search and file requests.

    Input: Azure connection details and a request token.
    Output: the configured app, ready to start.
    The page supplies the local request token automatically. Azure requests
    use the presenter identity, not per-user, document-level authorization.
    """
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def restrict_local_requests(request: Request, call_next):
        """Reject foreign hosts/origins or API calls without the capability.

        Input: a browser request and the next handler.
        Output: the response, or 403 if the request is not allowed.
        """
        if request.headers.get("host") != "127.0.0.1:8765":
            return Response(status_code=403)
        origin = request.headers.get("origin")
        if origin and origin != "http://127.0.0.1:8765":
            return Response(status_code=403)
        if request.url.path.startswith("/api/"):
            supplied = request.headers.get("x-demo-capability", "")
            if not secrets.compare_digest(supplied, capability):
                return Response(status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", response_class=HTMLResponse)
    def index():
        """Return the page with its request token and content-security policy."""
        html = (Path(__file__).parent / "index.html").read_text(encoding="utf-8")
        html = html.replace("__DEMO_CAPABILITY__", escape(capability, quote=True))
        return HTMLResponse(html, headers={
            "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        })

    @app.get("/favicon.ico")
    def favicon():
        return Response(status_code=204)

    @app.post("/api/search")
    async def search(request: Request):
        """Validate the form, query Search, and surface ranking/service errors.

        Input: search form values.
        Output: search results or an error.
        """
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("Search request must be an object")
            query = build_query(body)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc
        try:
            response = requests.post(
                f"{search_url}/indexes/archive-records/docs/search",
                params={"api-version": "2025-09-01"}, json=query,
                headers={"Authorization": f"Bearer {context.token('https://search.azure.com/')}"},
                timeout=60, allow_redirects=False,
            )
        except (AzureContextError, requests.RequestException) as exc:
            raise HTTPException(502, f"Search service request failed: {exc}") from exc
        if response.status_code != 200:
            raise HTTPException(502, f"Search service returned HTTP {response.status_code}: {response.text[:500]}")
        try:
            return prepare_results(response.json(), body.get("mode", "keyword"))
        except (ValueError, KeyError) as exc:
            raise HTTPException(502, f"Search results could not be ranked: {exc}") from exc

    @app.get("/api/file")
    def file(path: str):
        """Fetch an allowed synthetic file without exposing a public Blob URL.

        Input: the path to a demo file.
        Output: the file download or an error.
        """
        if not allowed_blob_path(path):
            raise HTTPException(400, "Invalid archive file reference")
        try:
            response = requests.get(
                f"{blob_url}/archive-originals/{quote(path, safe='/')}",
                headers={"Authorization": f"Bearer {context.token('https://storage.azure.com/')}",
                         "x-ms-version": "2023-11-03"},
                timeout=60, allow_redirects=False, stream=True,
            )
            if response.status_code != 200:
                raise HTTPException(502, f"Blob service returned HTTP {response.status_code}")
            content = bytearray()
            for chunk in response.iter_content(65536):
                content.extend(chunk)
                if len(content) > 1024 * 1024:
                    raise HTTPException(413, "Demo file is too large")
        except (AzureContextError, requests.RequestException) as exc:
            raise HTTPException(502, f"Blob service request failed: {exc}") from exc
        finally:
            if "response" in locals():
                response.close()
        return Response(bytes(content), media_type="application/pdf" if path.endswith(".pdf") else "text/plain",
                        headers={"Content-Disposition": "attachment"})

    return app


if __name__ == "__main__":
    try:
        context = AzureContext()
        search, blob, _, _ = context.endpoints()
    except (AzureContextError, requests.RequestException, KeyError) as exc:
        raise SystemExit(f"Cannot start the demo: {exc}") from exc
    capability = secrets.token_urlsafe(32)
    print("Archive Record Finder: http://127.0.0.1:8765", flush=True)
    uvicorn.run(create_app(context, search, blob, capability), host="127.0.0.1", port=8765, access_log=False)
